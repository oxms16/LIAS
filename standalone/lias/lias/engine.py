"""One configurable LIAS state machine, independent of experiments and hardware."""
from dataclasses import asdict, dataclass
from math import isfinite
from typing import Mapping

from ._auxiliary import Candidate
from ._controller import Joint
from ._signals import Signals
from .config import LiasConfig


@dataclass(frozen=True)
class Allocation:
    cores: int
    ways: int

    def __post_init__(self):
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 1
               for v in (self.cores, self.ways)):
            raise ValueError('Allocation needs positive integer cores and ways')


@dataclass(frozen=True)
class Classification:
    label: int
    begin_seconds: float
    end_seconds: float
    observed_seconds: float

    def __post_init__(self):
        if isinstance(self.label, bool) or self.label not in (0, 1, 2, 3):
            raise ValueError('RF label must be 0, 1, 2 or 3')
        times = (self.begin_seconds, self.end_seconds, self.observed_seconds)
        if not all(isfinite(t) for t in times) or not 0 <= times[0] < times[1] <= times[2]:
            raise ValueError('Invalid classification sample timestamps')


class _Bank:
    def __init__(self, config):
        a = config.auxiliary
        self.members = {'stall2_per_instruction': Candidate(
            a.features, a.denominator, config=a,
            gap_tolerance=config.detection.gap_tolerance_seconds)}
        self.last = None
        self.streak = 0
        self.previous = False

    def observe(self, frame, common):
        original = {'state': common['state'], 'ready': common['ucl_ready']}
        for key, source in dict(raw='raw_eie', value='eie', ucl='ucl', above='eie_above',
                                alarm='eie_alarm', new_alarm='eie_new_alarm',
                                streak='eie_streak', terms='eie_terms').items():
            original[key] = common.get(source)
        auxiliary = self.members['stall2_per_instruction'].update(dict(
            rates=frame['rates'], valid=frame['valid'],
            begin=frame['begin_seconds'], end=frame['end_seconds']))
        return {'original10': original, 'stall2_per_instruction': auxiliary}, {}

    def snapshot(self):
        return {name: {'baseline': detector.base, 'instruction_anchor': detector.anchor,
                       'features': detector.features, 'denominator': detector.denominator}
                for name, detector in self.members.items()}


class LiasEngine:
    """Feed PC intervals, resolve fresh RF requests, then acknowledge read-back actions.

    All timestamps must use the same monotonic clock. No application reports or
    latency targets are consumed. One engine owns one application's state.
    """
    def __init__(self, config: LiasConfig):
        self.config = config
        d, l = config.detection, config.learning
        self.signals = Signals(config.eie_features, config.iie_features,
            d.reference_samples, d.ucl_window, d.alpha, d.limit,
            confirmation=d.eie_confirmation, gap_tolerance=d.gap_tolerance_seconds)
        self.controller = Joint(asdict(config.resources), l.initial_tau, _Bank(config),
            mode=config.mode, learning=dict(samples=l.samples, beta=l.beta,
                quantile=l.quantile, confirmation=d.iie_confirmation,
                gap_tolerance=d.gap_tolerance_seconds))
        self.allocation = Allocation(config.resources.initial_cores, config.resources.initial_ways)
        self._sequence = 0
        self._last_frame_end = None
        self._pairs = []
        self._plan = None
        self._action_sequence = 0
        self._verification_after = None

    @property
    def learning(self):
        epoch = self.controller.s3.epoch
        return epoch is not None and len(epoch['fit']) < self.config.learning.samples

    @property
    def requested_interval_seconds(self):
        c = self.config.learning
        return c.learning_interval_seconds if self.learning else c.normal_interval_seconds

    def _frame(self, sample):
        # Explicit allowlist prevents a report or workload field becoming policy input.
        f = {name: sample[name] for name in ('begin_seconds', 'end_seconds', 'observed_seconds')}
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v)
                   for v in f.values()):
            raise ValueError('PC timestamps must be finite numbers')
        if not 0 <= f['begin_seconds'] < f['end_seconds'] <= f['observed_seconds']:
            raise ValueError('PC timestamps must satisfy 0 <= begin < end <= observed')
        if self._last_frame_end is not None and f['begin_seconds'] < self._last_frame_end - 1e-9:
            raise ValueError('PC intervals overlap or arrive out of order')
        rates = sample.get('rates') or {}
        if not isinstance(rates, Mapping):
            raise ValueError('rates must map counter names to numeric rates')
        rates = {p: v if isinstance(v, (int, float)) and not isinstance(v, bool)
                 else float('nan') for p, v in rates.items()}
        f.update(rates=rates, valid=sample.get('valid') is True,
                 full_interval=sample.get('full_interval') is True,
                 stream_frame_id=self._sequence)
        # A missing A counter must not invalidate an otherwise valid EIE/IIE sample.
        f['valid'] = f['valid'] and f['full_interval']
        self._sequence += 1
        self._last_frame_end = f['end_seconds']
        return f

    def observe(self, sample, *, observer=False):
        """Process a normal interval or a learning interval of the requested duration.

        observer=True evaluates signals without creating resource requests. This
        is suitable for fixed-allocation offline replay, not closed-loop results.
        """
        if self.controller.pending is not None:
            raise RuntimeError('Resolve and complete/cancel the pending request before observing')
        f = self._frame(sample)
        interval = self.requested_interval_seconds
        normal = self.config.learning.normal_interval_seconds
        duration = f['end_seconds'] - f['begin_seconds']
        # Capture completeness is supplied by the collector; also reject wrong-mode intervals.
        if not .8 * interval <= duration <= 1.5 * interval:
            f['valid'] = f['full_interval'] = False
        result = {'config_sha256': self.config.fingerprint, 'allocation': asdict(self.allocation),
                  'requested_interval_seconds': interval, 'ticket': None,
                  'stream_frame_id': f['stream_frame_id'], 'begin_seconds': f['begin_seconds'],
                  'end_seconds': f['end_seconds'], 'observed_seconds': f['observed_seconds']}
        override = None
        if self.learning and interval < normal:
            f['valid'] = f['valid'] and all(p in f['rates'] and isfinite(f['rates'][p])
                                          and f['rates'][p] >= 0
                                          for p in self.config.detection_features)
            half = self.signals.half_second_iie(f)
            override = self.controller.s3.observe(f, half, self.signals.baseline)
            result.update(half_iie=half, half_policy=override)
            if not f['valid']:
                self._pairs.clear()
                self.controller.gap()
                self.signals.detector.streak = 0
                self.signals.last_end = None
                return result
            if self._pairs and (abs(f['begin_seconds'] - self._pairs[-1]['end_seconds']) >
                                self.config.detection.gap_tolerance_seconds):
                self._pairs.clear()
                self.controller.gap()
            self._pairs.append(f)
            count = round(normal / interval)
            if len(self._pairs) < count:
                result['next_interval_seconds'] = self.requested_interval_seconds
                # The final learning sample can be an odd half-frame; discard its unfinished pair.
                if not self.learning:
                    self._pairs.clear()
                return result
            seconds = sum(x['end_seconds'] - x['begin_seconds'] for x in self._pairs)
            f = dict(f, begin_seconds=self._pairs[0]['begin_seconds'], rates={
                p: sum(x['rates'][p] * (x['end_seconds'] - x['begin_seconds']) for x in self._pairs) / seconds
                for p in self.config.detection_features})
            self._pairs.clear()
        common = self.signals.update(f)
        if observer:
            channels, _ = self.controller.bank.observe(f, common)
            policy = override or self.controller.s3.observe(f, common, self.signals.baseline)
            result.update(signals=common, channels=channels, iie_policy=policy)
        else:
            channels, _, joint = self.controller.observe(f, common, self.signals.baseline,
                self.allocation.cores, self.allocation.ways, policy_override=override)
            result.update(signals=common, channels=channels, joint=joint, ticket=joint['ticket'])
        result['next_interval_seconds'] = self.requested_interval_seconds
        return result

    def resolve(self, classification: Classification | None = None):
        """Turn the current request into a capped allocation plan. Does not execute it."""
        ticket = self.controller.pending
        if ticket is None or self._plan is not None:
            raise RuntimeError('Expected one unresolved request')
        if ticket['needs_rf']:
            if classification is None:
                raise ValueError('A fresh classification is required')
            if classification.begin_seconds < ticket['trigger_observed_seconds']:
                raise ValueError('Classification sample predates the localization request')
            duration = classification.end_seconds - classification.begin_seconds
            interval = self.config.learning.normal_interval_seconds
            if not .8 * interval <= duration <= 1.5 * interval:
                raise ValueError('Classification requires a complete normal-length sample')
        elif classification is not None:
            raise ValueError('This request does not need classification')
        self._plan = self.controller.resolve(dict(ticket), classification.label if classification else None)
        self._verification_after = (classification.observed_seconds if classification
                                    else ticket['trigger_observed_seconds'])
        return dict(self._plan)

    def complete(self, actual: Allocation, verified_seconds: float):
        """Acknowledge resource read-back. Mismatches fail without starting learning."""
        if self._plan is None:
            raise RuntimeError('Resolve a request before acknowledging an action')
        plan = self._plan
        if actual != Allocation(plan['to_cores'], plan['to_ways']):
            raise ValueError('Resource read-back differs from the requested allocation')
        if not isfinite(verified_seconds) or verified_seconds < self._verification_after:
            raise ValueError('Invalid resource verification timestamp')
        action = None
        if plan['changes_resources']:
            self._action_sequence += 1
            action = dict(plan, id=self._action_sequence, verified=True,
                          verified_seconds=verified_seconds)
        self.controller.finish(plan, action)
        if action is not None:
            self.signals.intervened(verified_seconds)
        self.allocation = actual
        self._pairs.clear()
        self._plan = None
        self._verification_after = None
        return action

    def cancel(self):
        """Abort a pending request, e.g. after collection or actuator failure.

        The hardware adapter remains responsible for recovery and read-back;
        cancellation never assumes a resource change succeeded.
        """
        self.controller.pending = None
        self._plan = None
        self._verification_after = None
        self._pairs.clear()
        self.controller.gap()
        self.signals.detector.streak = 0
        self.signals.last_end = None

    def snapshot(self):
        return dict(config_sha256=self.config.fingerprint, allocation=asdict(self.allocation),
                    reference=self.signals.baseline, controller=self.controller.snapshot(),
                    next_interval_seconds=self.requested_interval_seconds)
