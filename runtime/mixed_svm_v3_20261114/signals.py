"""Verbatim qualified formulas; no input-driver, model or latency access."""
import math
from collections import deque
import numpy as np

class Signals:
    """Author-code abs EIE/raw-window UCL and formula-based signed IIE.

    The first n valid frames give a frozen causal prefix baseline. This bounded
    readiness implementation does not implement the manuscript stable-window
    update policy, nor change the baseline after an action.
    """
    def __init__(self, eie_features, iie_features, baseline_frames=20,
                 window=20, alpha=.3, L=3., floor=1.):
        self.eie = list(eie_features)
        self.iie = list(iie_features)
        self.features = list(dict.fromkeys(self.eie+self.iie))
        self.n, self.window, self.alpha, self.L, self.floor = baseline_frames, window, alpha, L, floor
        if self.n < 1 or window < 2 or not 0 < alpha <= 1 or floor <= 0:
            raise ValueError('Invalid signal parameters')
        self.rows, self.baseline = [], None
        self.raw_window = deque(maxlen=window)
        self.z = None

    def update(self, rates):
        if rates is None or any(p not in rates or not math.isfinite(rates[p]) or rates[p] < 0 for p in self.features):
            return {'state': 'invalid'}
        if self.baseline is None:
            self.rows.append({p: rates[p] for p in self.features})
            if len(self.rows) < self.n:
                return {'state': 'fitting', 'frames': len(self.rows)}
            self.baseline = {p: sum(r[p] for r in self.rows)/self.n for p in self.features}
            return {'state': 'baseline_ready', 'baseline': self.baseline,
                    'floored_features': [p for p in self.features if self.baseline[p] < self.floor]}
        terms = {p: (rates[p]-self.baseline[p])/max(self.baseline[p], self.floor) for p in self.features}
        raw = sum(abs(terms[p]) for p in self.eie)/len(self.eie)
        self.z = raw if self.z is None else self.alpha*raw+(1-self.alpha)*self.z
        self.raw_window.append(raw)
        mu = sum(self.raw_window)/len(self.raw_window)
        std = math.sqrt(sum((v-mu)**2 for v in self.raw_window)/len(self.raw_window))+1e-6
        return {'state': 'observed', 'terms': terms, 'raw_eie': raw, 'eie': self.z,
                'ucl': mu+self.L*std*math.sqrt(self.alpha/(2-self.alpha)),
                'ucl_ready': len(self.raw_window) == self.window,
                'iie': sum(terms[p] for p in self.iie)/len(self.iie)}

class Candidate:
    def __init__(self, features, denominator=None, native_old=False):
        self.features, self.denominator = list(features), denominator
        self.native_old = native_old
        self.prefix, self.base = [], None
        self.anchor, self.z = None, 0. if native_old else None
        self.window = deque(maxlen=20)
        self.streak, self.previous = 0, False
        self.last_end = None

    def representation(self, rates):
        scale = self.anchor/rates[self.denominator] if self.denominator else 1.
        return {k: rates[k]*scale for k in self.features}

    def update(self, frame):
        rates = frame['rates']
        good = frame['valid'] and all(k in rates and math.isfinite(rates[k]) and rates[k] >= 0
                                     for k in self.features)
        if self.denominator:
            good = good and rates.get(self.denominator, 0) > 0
        if not good:
            self.streak, self.previous, self.last_end = 0, False, None
            return {'state': 'invalid', 'ready': False}
        if self.last_end is not None and frame['begin']-self.last_end > .05:
            self.streak, self.previous = 0, False
        self.last_end = frame['end']
        if self.base is None:
            self.prefix.append(rates)
            if len(self.prefix) < 20:
                return {'state': 'fitting', 'ready': False}
            self.anchor = np.mean([r[self.denominator] for r in self.prefix]) if self.denominator else None
            self.base = {k: float(np.mean([self.representation(r)[k] for r in self.prefix])) for k in self.features}
            return {'state': 'baseline_ready', 'ready': False}
        x = self.representation(rates)
        terms = {k: (x[k]-self.base[k])/max(self.base[k], 1.) for k in self.features}
        raw = float(np.mean([abs(v) for v in terms.values()]))
        self.z = raw if self.z is None else .3*raw+.7*self.z
        self.window.append(self.z if self.native_old else raw)
        sigma = float(np.std(self.window))
        sigma = max(sigma, 1e-6) if self.native_old else sigma+1e-6
        ucl = float(np.mean(self.window))+3*sigma*math.sqrt(.3/1.7)
        ready = len(self.window) == 20
        above = ready and self.z > ucl
        self.streak = self.streak+1 if above else 0
        alarm = self.streak >= 3
        new = alarm and not self.previous
        self.previous = alarm
        return {'state': 'observed', 'ready': ready, 'raw': raw, 'value': self.z,
                'ucl': ucl, 'above': above, 'alarm': alarm, 'new_alarm': new,
                'streak': self.streak, 'terms': terms}

class Bank:
    def __init__(self,p,tau):
        self.p,self.tau=p,tau
        old,new=p['eie_features'],p['source_spec']['candidate_features']
        self.members={'original10':Candidate(old),'original10_per_instruction':Candidate(old,'instructions'),
                      'stall2_native':Candidate(new),'stall2_per_instruction':Candidate(new,'instructions')}
        self.streak=0; self.last=None; self.previous=False

    def observe(self,frame,common):
        f={'rates':frame['rates'],'valid':frame['valid'],'begin':frame['begin_seconds'],'end':frame['end_seconds']}
        result={k:d.update(f) for k,d in self.members.items()}
        ready=bool(common.get('ucl_ready')) and frame['valid']
        gap=self.last is not None and f['begin']-self.last>.05
        if gap: self.streak=0; self.previous=False
        above=bool(ready and common['iie']>self.tau)
        self.streak=self.streak+1 if above else 0
        alarm=ready and self.streak>=3
        iie={'ready':ready,'value':common.get('iie'),'threshold':self.tau,'above':above,
             'streak':self.streak,'alarm':bool(alarm),'new_alarm':bool(alarm and not self.previous),
             'role':'fixed-resource observer;no S3 action/threshold update executed'}
        self.previous=bool(alarm); self.last=f['end'] if frame['valid'] else None
        return result,iie

    def snapshot(self):
        return {name:{'baseline':d.base,'instruction_anchor':float(d.anchor) if d.anchor is not None else None,
                      'features':d.features,'denominator':d.denominator} for name,d in self.members.items()}

