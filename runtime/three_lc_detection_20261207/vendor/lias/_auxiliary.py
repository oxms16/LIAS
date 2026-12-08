"""Auxiliary A extracted from the recorded Candidate implementation."""
import math
from collections import deque
import numpy as np


class Candidate:
    def __init__(self, features, denominator=None, native_old=False, *, config=None, gap_tolerance=.05):
        self.config = config
        self.gap_tolerance = gap_tolerance
        self.features, self.denominator = list(features), denominator
        self.native_old = native_old
        self.prefix, self.base = [], None
        self.anchor, self.z = None, 0. if native_old else None
        self.window = deque(maxlen=config.ucl_window if config else 20)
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
            denominator = rates.get(self.denominator, 0)
            good = good and math.isfinite(denominator) and denominator > 0
        if not good:
            self.streak, self.previous, self.last_end = 0, False, None
            return {'state': 'invalid', 'ready': False}
        if self.last_end is not None and frame['begin']-self.last_end > self.gap_tolerance:
            self.streak, self.previous = 0, False
        self.last_end = frame['end']
        if self.base is None:
            self.prefix.append(rates)
            if len(self.prefix) < (self.config.reference_samples if self.config else 20):
                return {'state': 'fitting', 'ready': False}
            self.anchor = np.mean([r[self.denominator] for r in self.prefix]) if self.denominator else None
            self.base = {k: float(np.mean([self.representation(r)[k] for r in self.prefix])) for k in self.features}
            return {'state': 'baseline_ready', 'ready': False}
        x = self.representation(rates)
        terms = {k: (x[k]-self.base[k])/max(self.base[k], self.config.denominator_floor if self.config else 1.) for k in self.features}
        raw = float(np.mean([abs(v) for v in terms.values()]))
        alpha = self.config.alpha if self.config else .3
        self.z = raw if self.z is None else alpha*raw+(1-alpha)*self.z
        self.window.append(self.z if self.native_old else raw)
        sigma = float(np.std(self.window))
        sigma = max(sigma, 1e-6) if self.native_old else sigma+(self.config.epsilon if self.config else 1e-6)
        ucl = float(np.mean(self.window))+(self.config.limit if self.config else 3)*sigma*math.sqrt(alpha/(2-alpha))
        ready = len(self.window) == self.window.maxlen
        above = ready and self.z > ucl
        self.streak = self.streak+1 if above else 0
        alarm = self.streak >= (self.config.confirmation if self.config else 3)
        new = alarm and not self.previous
        self.previous = alarm
        return {'state': 'observed', 'ready': ready, 'raw': raw, 'value': self.z,
                'ucl': ucl, 'above': above, 'alarm': alarm, 'new_alarm': new,
                'streak': self.streak, 'terms': terms}

