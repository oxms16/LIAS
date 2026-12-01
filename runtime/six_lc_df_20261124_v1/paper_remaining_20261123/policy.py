"""Adapters around byte-identical frozen formulas/controller; no alternate algorithm."""
import copy
from common import HERE, read
from signals_live import Signals
from controller import Joint, S3
from screen import Candidate
from rf_inference import FrozenRF

A_FEATURES = ['resource_stalls.any', 'cycle_activity.stalls_l1d_miss']


class Bank:
    def __init__(self):
        self.members = {'stall2_per_instruction': Candidate(A_FEATURES, 'instructions')}
        self.last = None
        self.streak = 0
        self.previous = False

    def snapshot(self):
        # Same persisted schema as the qualified moving-reference RF adapter.
        # This is reporting only; it must not modify live detector state.
        return copy.deepcopy({name: {
            'baseline': detector.base,
            'instruction_anchor': float(detector.anchor) if detector.anchor is not None else None,
            'features': detector.features, 'denominator': detector.denominator,
        } for name, detector in self.members.items()})

    def observe(self, f, common):
        original = {'state': common['state'], 'ready': common['ucl_ready'],
                    **{key: common.get(field) for key, field in {
                        'raw': 'raw_eie', 'value': 'eie', 'ucl': 'ucl', 'above': 'eie_above',
                        'alarm': 'eie_alarm', 'new_alarm': 'eie_new_alarm', 'streak': 'eie_streak'}.items()}}
        auxiliary = self.members['stall2_per_instruction'].update({
            'valid': f['valid'], 'rates': f['rates'], 'begin': f['begin_seconds'], 'end': f['end_seconds']})
        return {'original10': original, 'stall2_per_instruction': auxiliary}, {}


class Monitor:
    def __init__(self, app, case, tau):
        self.app, self.case = app, case
        self.raw_only = case['stage'] == 'selection'
        if self.raw_only:
            self.off, self.system, self.full = False, False, False
            self.events = list(dict.fromkeys(case['selection_events'] + ['cpu-cycles', 'instructions']))
            self.control = self.observer = self.forest = self.signals = None
            return
        self.off = case['stage'] == 'F' and case['variant'] == 'off'
        self.system = case['stage'] in ('E', 'F') and not self.off
        self.full = case['variant'] in ('joint', 'full') or case['stage'] in ('C', 'profile')
        iie = app['iie_features'] or []
        if case['stage'] in ('B', 'baseline') or case['stage'] == 'F' and case['variant'] == 'EIE+A+RF':
            iie = []
        if self.full and not iie:
            raise ValueError('Missing original IIE PC selection for ' + case['application'])
        self.signals = Signals(app['eie_features'], iie, 20, 20, .3, 3)
        self.events = list(dict.fromkeys(app['eie_features'] + iie +
            (A_FEATURES if self.system else []) + ['cpu-cycles', 'instructions']))
        self.control = Joint({}, tau, Bank(), 'C' if self.full else 'B', case['seed']) if self.system else None
        self.observer = S3(tau) if case['stage'] == 'C' else None
        self.forest = FrozenRF(HERE / 'models' / case['application'] / 'rf_arrays.npz') if self.system else None

    def observe(self, f, report, cores, ways, half=False, combined=None):
        result = {}
        if self.off or self.raw_only:
            return result
        if half:
            result['half_iie'] = self.signals.half_second_iie(f)
            policy = self.control.s3.observe(f, result['half_iie'], self.signals.baseline)
            result['half_policy'] = policy
            if combined is None:
                return result
            obs = self.signals.update(combined, report, self.app['qos_ms'])
            result['signals'] = obs
            channels, _, joint = self.control.observe(combined, obs, self.signals.baseline, cores, ways, policy_override=policy)
        else:
            obs = self.signals.update(f, report, self.app['qos_ms'])
            if not self.signals.iie and obs.get('eie') is not None:
                # EIE-only observation is valid even though IIE was intentionally
                # not sampled. Keep S3 unknown via iie=None; preserve EIE growth.
                obs['state'] = 'observed'
                obs['IIE_sampling'] = 'not_sampled_by_this_monitoring_variant'
            result['signals'] = obs
            if self.control:
                channels, _, joint = self.control.observe(f, obs, self.signals.baseline, cores, ways)
            elif self.observer:
                result['iie_policy'] = self.observer.observe(f, obs, self.signals.baseline)
        if self.control:
            result.update(source_detectors=channels, joint=joint)
        return result

    def gap(self):
        if self.control:
            self.control.gap()
        if self.observer:
            self.observer.gap()
