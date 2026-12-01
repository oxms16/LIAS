"""Explicit single-LC CPU/LLC adapters descended from the original comparison.

No hardware I/O. Five-report scheduling belongs to the engine. CLITE keeps the
existing latency-minimization GP/EI objective, but only fits observed labels.
OLPart retains the original constant-context single-LC adapter, not full OLLinUCB.
"""
import warnings
import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern, ConstantKernel


class Baseline:
    def __init__(self, method, seed):
        if method not in ('PARTIES', 'CLITE', 'OLPart'):
            raise ValueError(method)
        self.method, self.seed = method, seed
        self.rng = np.random.RandomState(seed + 100000)
        self.wheel, self.observations = 0, []
        self.X, self.y = [], []
        self.cpu_A, self.cpu_b = np.ones(6), np.zeros(6)
        self.llc_A, self.llc_b = np.ones(12), np.zeros(12)
        self.first = True
        self.gp = GaussianProcessRegressor(
            kernel=ConstantKernel(1., (1e-3, 1e3)) * Matern(length_scale=1., nu=2.5),
            random_state=42)

    def observe(self, p99_ms, cores, ways):
        latency = float(p99_ms)
        if not np.isfinite(latency) or latency < 0:
            raise ValueError('Feedback must be a real finite nonnegative latency')
        if not 1 <= cores <= 6 or not 1 <= ways <= 12:
            raise ValueError('Observed allocation outside shared domain')
        self.observations.append(dict(p99_ms=latency, cores=cores, ways=ways))
        target = [cores, ways]
        details = {}
        if self.method == 'PARTIES':
            slack = (10. - latency) / 10.
            delta = 1 if slack < .05 else -1 if slack > .2 else 0
            wheel = self.wheel
            if delta:
                maximum = 6 if wheel == 0 else 12
                # Same rotator: a saturated resource is not replaced by the
                # other resource during this decision.
                target[wheel] = max(1, min(maximum, target[wheel] + delta))
                self.wheel = (wheel + 1) % 2
            details = dict(slack=slack, resource_wheel=wheel)
        elif self.method == 'OLPart':
            reward = -latency
            self.cpu_A[cores - 1] += 1
            self.cpu_b[cores - 1] += reward
            self.llc_A[ways - 1] += 1
            self.llc_b[ways - 1] += reward
            if self.first:
                self.first = False
                target = [3, 8]
            else:
                scores = []
                for a, b in [(self.cpu_A, self.cpu_b), (self.llc_A, self.llc_b)]:
                    ucb = b / a + .1 * np.sqrt(1. / a)
                    scores.append(ucb)
                    target[len(scores) - 1] = int(self.rng.choice(np.flatnonzero(ucb == ucb.max()))) + 1
            details = dict(reward=reward, context='constant_one', alpha=.1)
        else:
            self.X.append([cores, ways])
            self.y.append(latency)
            with warnings.catch_warnings(record=True) as captured:
                warnings.simplefilter('always')
                self.gp.fit(np.asarray(self.X), np.asarray(self.y))
            best_ei = 1e-4
            best_y = min(self.y)

            def expected_improvement(config):
                mu, sigma = self.gp.predict(np.asarray(config).reshape(1, -1), return_std=True)
                sigma = np.maximum(sigma, 1e-10)
                z = (best_y - mu) / sigma
                return float(((best_y - mu) * norm.cdf(z) + sigma * norm.pdf(z))[0])

            searches = []
            for _ in range(10):
                result = minimize(lambda c: -expected_improvement(c),
                                  self.rng.uniform([1, 1], [6, 12]),
                                  bounds=[(1, 6), (1, 12)], method='L-BFGS-B')
                ei = -float(result.fun)
                candidate = np.clip(np.rint(result.x), [1, 1], [6, 12]).astype(int)
                searches.append(dict(candidate=candidate.tolist(), ei=ei, converged=bool(result.success)))
                if ei > best_ei:
                    target, best_ei = candidate.tolist(), ei
            details = dict(real_training_labels=len(self.y), pseudo_labels=0,
                           objective='minimize_observed_period_P99_ms', searches=searches,
                           gp_warnings=[str(w.message) for w in captured])
        return dict(target_cores=int(target[0]), target_ways=int(target[1]),
                    method=self.method, adaptation='legacy_single_LC_CPU_LLC_v1',
                    feedback=latency, decision_number=len(self.observations), details=details)
