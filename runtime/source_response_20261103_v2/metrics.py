"""Counter-only diagnostic signals; no QPS/latency/stressor identity inputs."""
import math
from collections import deque


class SourceSignals:
    def __init__(self, p, tau=None):
        self.p, self.tau = p, tau
        self.features = list(dict.fromkeys(p['eie_features'] + p['iie_features']))
        self.history, self.baseline = [], None
        self.ewma = {'signed': 0., 'absolute': 0.}
        self.windows = {key: deque(maxlen=p['ucl_window']) for key in self.ewma}
        self.streaks = {'signed': 0, 'absolute': 0, 'iie': 0}

    def update(self, rates):
        if rates is None or any(f not in rates or not math.isfinite(rates[f]) or rates[f] < 0 for f in self.features):
            self.streaks = {key: 0 for key in self.streaks}
            return {'state': 'invalid'}
        if self.baseline is None:
            self.history.append({f: rates[f] for f in self.features})
            if len(self.history) < self.p['baseline_frames']:
                return {'state': 'fitting', 'frames': len(self.history)}
            self.baseline = {f: sum(row[f] for row in self.history) / len(self.history) for f in self.features}
            return {'state': 'baseline_ready', 'baseline': self.baseline,
                    'floored_features': [f for f in self.features if self.baseline[f] < self.p['baseline_floor_native_units_per_second']]}
        terms = {f: (rates[f] - self.baseline[f]) / max(self.baseline[f], self.p['baseline_floor_native_units_per_second']) for f in self.features}
        iie = sum(terms[f] for f in self.p['iie_features']) / len(self.p['iie_features'])
        raw = {'signed': sum(terms[f] for f in self.p['eie_features']) / len(self.p['eie_features']),
               'absolute': sum(abs(terms[f]) for f in self.p['eie_features']) / len(self.p['eie_features'])}
        result = {'state': 'observed', 'terms': terms, 'iie': iie, 'eie': {}}
        for key in self.ewma:
            self.ewma[key] = self.p['alpha'] * raw[key] + (1-self.p['alpha']) * self.ewma[key]
            window = self.windows[key]; window.append(self.ewma[key])
            ready = len(window) == self.p['ucl_window']
            mu = sum(window) / len(window)
            sigma = math.sqrt(sum((v-mu)**2 for v in window) / len(window))
            ucl = mu + self.p['ucl_L'] * max(sigma, self.p['ucl_sigma_floor']) * math.sqrt(self.p['alpha']/(2-self.p['alpha']))
            above = ready and self.ewma[key] > ucl
            self.streaks[key] = self.streaks[key]+1 if above else 0
            result['eie'][key] = {'raw': raw[key], 'value': self.ewma[key], 'ucl': ucl, 'ready': ready,
                                  'above': above, 'streak': self.streaks[key],
                                  'alarm': self.streaks[key] >= self.p['consecutive'],
                                  'new_alarm': self.streaks[key] == self.p['consecutive']}
        above = self.tau is not None and iie > self.tau
        self.streaks['iie'] = self.streaks['iie']+1 if above else 0
        result.update({'tau': self.tau, 'iie_above': above, 'iie_streak': self.streaks['iie'],
                       'iie_alarm': self.streaks['iie'] >= self.p['consecutive'],
                       'iie_new_alarm': self.streaks['iie'] == self.p['consecutive']})
        return result
