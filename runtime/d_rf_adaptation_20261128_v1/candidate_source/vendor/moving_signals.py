"""Moving PC reference shared by the EIE and IIE formulas."""

from collections import deque
from math import fsum, isfinite, sqrt
from statistics import stdev


class MovingReference:
    def __init__(self, features, window):
        self.features = tuple(dict.fromkeys(features))
        self.samples = deque(maxlen=window)

    def valid(self, rates):
        return rates is not None and all(
            p in rates and isfinite(rates[p]) and rates[p] >= 0 for p in self.features
        )

    def means(self):
        if len(self.samples) < self.samples.maxlen:
            return None
        return {
            p: fsum(values) / len(values)
            for p, values in zip(self.features, zip(*self.samples))
        }

    def admit(self, rates):
        self.samples.append(tuple(rates[p] for p in self.features))


def relative_deviations(rates, means, features):
    """Evaluate finite terms with positive references, in declared PC order."""
    return {p: (rates[p] - means[p]) / means[p] for p in features if means[p] > 0}


def average(terms, absolute=False):
    if not terms:
        return None
    return fsum(abs(value) if absolute else value for value in terms.values()) / len(terms)


class EIE:
    def __init__(self, window, alpha, scale, confirmation, *, absolute, ucl_source):
        if window < 2 or not 0 < alpha < 1 or confirmation < 1:
            raise ValueError('Invalid EIE settings')
        if ucl_source not in ('smoothed', 'raw'):
            raise ValueError('Unknown UCL source')
        self.window = deque(maxlen=window)
        self.alpha = alpha
        self.multiplier = scale * sqrt(alpha / (2 - alpha))
        self.confirmation = confirmation
        self.absolute = absolute
        self.ucl_source = ucl_source
        self.value = None
        self.streak = 0

    def update(self, terms, *, adjacent=True):
        raw = average(terms, self.absolute)
        if not adjacent or raw is None:
            self.streak = 0
        if raw is None:
            return dict(raw=None, value=None, ucl=None, above=False, alarm=False, new_alarm=False)

        self.value = raw if self.value is None else self.alpha * raw + (1 - self.alpha) * self.value
        self.window.append(self.value if self.ucl_source == 'smoothed' else raw)
        ucl = None
        if len(self.window) == self.window.maxlen:
            if self.ucl_source == 'smoothed':
                # The original manuscript uses the sample SD and no additive epsilon.
                deviation = stdev(self.window)
            else:
                mean = fsum(self.window) / len(self.window)
                deviation = sqrt(fsum((v - mean) ** 2 for v in self.window) / len(self.window)) + 1e-6
            ucl = fsum(self.window) / len(self.window) + self.multiplier * deviation
        above = ucl is not None and self.value > ucl
        self.streak = self.streak + 1 if above else 0
        return dict(raw=raw, value=self.value, ucl=ucl, above=above,
                    alarm=self.streak >= self.confirmation, new_alarm=self.streak == self.confirmation)


def admit_stable(frame, report, qos_ms, last_action_end=None):
    """Development rule. A report observed during the complete PC frame qualifies it."""
    if report is None or report['completed_since_last_report'] <= 0:
        return False
    begin, end = frame['begin_seconds'], frame['end_seconds']
    observed = report['observed_seconds']
    if last_action_end is not None:
        # Use a full post-action PC interval and allow one reporting period to expire.
        if begin < last_action_end or observed < last_action_end + 1.0:
            return False
    return begin < observed <= end and isfinite(report['p99_ms']) and report['p99_ms'] <= qos_ms
