"""Shared development signals and mode switches; no driver/QoS input or I/O."""
import math
import random
from collections import Counter, deque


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


def partition(cores, ways):
    """Socket0 budget:10cores/20ways; give each workload nonempty resources."""
    if not isinstance(cores, int) or not isinstance(ways, int) or not 1 <= cores < 10 or not 1 <= ways < 20:
        raise ValueError('Resource partition must leave LC and BE resources')
    lc_mask = ((1 << ways)-1) << (20-ways)
    be_mask = ((1 << 20)-1) ^ lc_mask
    return {'cores': cores, 'ways': ways,
            'lc_cpus': ','.join(map(str, range(cores))),
            'be_cpus': ','.join(map(str, range(cores, 10))),
            'lc_mask': hex(lc_mask), 'be_mask': hex(be_mask)}


def cpu_set(text):
    result = set()
    for part in text.split(','):
        span = part.strip().split('-')
        if len(span) == 1:
            result.add(int(span[0]))
        elif len(span) == 2:
            result.update(range(int(span[0]), int(span[1])+1))
        else:
            raise ValueError('Invalid CPU range')
    return result


class Decisions:
    """Bounded expansion proposals for branch checks, not a complete scheduler.

    Identical common rules; A/B only switch threshold, B/C only enable IIE.
    Both alarms merge CPU requests by max rather than adding the same expansion
    twice. No downscaling or baseline reset is claimed by this readiness code.
    RF0 uses the historical recent-mode then CPU/cache random fallback, with an
    explicit seed and recorded choice rather than implicit global randomness.
    """
    def __init__(self, mode, tau, T=.15, k=3, max_cores=5, max_ways=12, fallback_seed=42):
        if mode not in ['A', 'B', 'C', 'I']:
            raise ValueError('Unknown ablation mode')
        self.mode, self.tau, self.T, self.k = mode, tau, T, k
        self.max_cores, self.max_ways = max_cores, max_ways
        self.eie_streak = self.iie_streak = 0
        self.previous_eie = None
        self.rf_history = deque(maxlen=5)
        self.rng = random.Random(fallback_seed)

    def update(self, observation, rf, cores, ways):
        if observation['state'] != 'observed':
            self.eie_streak = self.iie_streak = 0
            return {'state': observation['state'], 'proposed': None}
        if rf not in [0, 1, 2, 3]:
            raise ValueError('Unknown RF class')
        self.rf_history.append(rf)
        threshold = self.T if self.mode == 'A' else observation['ucl']
        ready = observation['ucl_ready']  # common warm-up gates A/B/C/I alike
        eie_above = ready and observation['eie'] > threshold
        iie_above = ready and observation['iie'] > self.tau
        self.eie_streak = self.eie_streak+1 if eie_above else 0
        self.iie_streak = self.iie_streak+1 if iie_above else 0
        use_eie = self.mode != 'I' and self.eie_streak >= self.k
        use_iie = self.mode in ['C', 'I'] and self.iie_streak >= self.k
        result = {'state': 'observed', 'mode': self.mode, 'eie_threshold': threshold,
                  'eie_streak': self.eie_streak, 'iie_streak': self.iie_streak,
                  'eie_branch': use_eie, 'iie_branch': use_iie, 'rf': rf, 'proposed': None}
        cpu_delta = 2 if use_iie else 0
        cache_delta = 0
        if use_eie:
            resolved = rf or Counter(self.rf_history).most_common(1)[0][0]
            if resolved == 0:
                resolved = self.rng.choice([1, 2])
                result['rf0_seeded_fallback'] = resolved
            result['resolved_rf'] = resolved
            growth = ((observation['eie']-self.previous_eie)/self.previous_eie
                      if self.previous_eie is not None and self.previous_eie > 0 else 0)
            if resolved == 1:
                cpu_delta = max(cpu_delta, 1 if growth < 1 else 2)
            elif resolved in [2, 3]:
                cache_delta = 2 if growth < 1 else 4
        new_cores = min(self.max_cores, cores+cpu_delta)
        new_ways = min(self.max_ways, ways+cache_delta)
        if new_cores != cores or new_ways != ways:
            result['proposed'] = partition(new_cores, new_ways)
            self.eie_streak = self.iie_streak = 0
        else:
            result['at_budget_or_no_action'] = use_eie or use_iie
        self.previous_eie = observation['eie']
        return result
