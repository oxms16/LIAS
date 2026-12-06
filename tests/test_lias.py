"""Core migration parity and integration contract tests; never use hardware."""
import copy
import gzip
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

import numpy as np

from lias import (Allocation, AuxiliaryConfig, Classification, DetectionConfig,
                  LearningConfig, LiasConfig, LiasEngine, ResourceConfig)
from lias._auxiliary import Candidate
from lias._controller import S3, Joint, route
from lias.classifier import RandomForest
from lias.cli import main
from lias.service import LiasService

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def configuration(**changes):
    return replace(LiasConfig('example', ('e',), ('i',), LearningConfig(.2),
                   auxiliary=AuxiliaryConfig(features=('a', 'b'))), **changes)


def frame(begin, *, duration=1., rate=1., **changes):
    f = dict(begin_seconds=begin, end_seconds=begin+duration,
             observed_seconds=begin+duration+.01, valid=True, full_interval=True,
             rates={'e': rate, 'i': rate, 'a': 1., 'b': 1., 'instructions': 10.})
    f.update(changes)
    return f


class ConfigTests(unittest.TestCase):
    def test_roundtrip_and_reject_unknown_fields(self):
        c = configuration()
        self.assertEqual(LiasConfig.from_dict(json.loads(json.dumps(c.to_dict()))), c)
        self.assertEqual(c.fingerprint, LiasConfig.from_dict(c.to_dict()).fingerprint)
        self.assertNotEqual(c.fingerprint, replace(c, mode='I').fingerprint)
        for invalid in [dict(c.to_dict(), online_p99_ms=10), dict(c.to_dict(), eie_features='e'),
                        dict(c.to_dict(), detection={'ucl_window': 1}),
                        dict(c.to_dict(), resources={'max_cores': 1}),
                        dict(c.to_dict(), learning={'initial_tau': float('nan')}),
                        dict(c.to_dict(), learning={'initial_tau': .1, 'learning_interval_seconds': .3})]:
            with self.assertRaises(ValueError):
                LiasConfig.from_dict(invalid)

    def test_example_paths_resolve_from_config(self):
        paths = list((ROOT/'examples/configs').glob('*.json'))
        self.assertEqual(len(paths), 3)
        for path in paths:
            c = LiasConfig.load(path)
            self.assertTrue(Path(c.model_path).is_file())
            RandomForest(c.model_path, c.rf_features, c.model_sha256)


class MigrationParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = ROOT/'runtime/moving_ref_rf_bic_20261123'
        cls.moving = load('moving_signals', base/'moving_signals.py')
        sys.modules['moving_signals'] = cls.moving
        cls.signals = load('legacy_current_signals', base/'signals_live.py')
        cls.controller = load('legacy_current_controller', base/'controller.py')
        cls.auxiliary = load('legacy_current_auxiliary', ROOT/'runtime/eie_screen_20261106/screen.py')

    def test_default_signals_and_auxiliary_match_current_source(self):
        cfg = configuration()
        new = LiasEngine(cfg)
        old = self.signals.Signals(['e'], ['i'], 20, 20, .3, 3)
        aux = self.auxiliary.Candidate(['a', 'b'], 'instructions')
        rng = random.Random(31)
        for n in range(220):
            f = frame(float(n), rate=(1. if n < 60 else 3.)+rng.random()*.2)
            f['rates']['a'] = 1.+rng.random()*(5 if n > 100 else .1)
            if n in (46, 135):
                f['valid'] = False
            actual = new.observe(f, observer=True)
            self.assertEqual(actual['signals'], old.update(f))
            self.assertEqual(actual['channels']['stall2_per_instruction'], aux.update(dict(
                rates=f['rates'], valid=f['valid'], begin=f['begin_seconds'], end=f['end_seconds'])))

    def test_learning_and_smoothing_match_source(self):
        old = self.controller.S3(.2)
        new = S3(.2)
        action = dict(id=1, verified=True, changes_resources=True, verified_seconds=10.,
                      from_cores=3, to_cores=4, from_ways=8, to_ways=8, action_role='test')
        old.intervene(action)
        new.intervene(action)
        for n in range(30):
            f = frame(10+n*.5, duration=.5)
            f['stream_frame_id'] = n
            common = dict(state='observed', iie=(n+1)*.025, ucl_ready=True)
            self.assertEqual(old.observe(f, common, {}), new.observe(f, common, {}))
            if n >= 10:
                self.assertEqual(old.smooth(f), new.smooth(f))
        self.assertEqual(old.snapshot(), new.snapshot())

    def test_default_end_to_end_decisions_and_half_second_learning_match(self):
        from lias.engine import _Bank
        cfg = configuration(mode='C')
        engine = LiasEngine(cfg)
        old_signals = self.signals.Signals(['e'], ['i'], 20, 20, .3, 3)
        old_control = self.controller.Joint({}, .2, _Bank(cfg))
        clock, sequence = 0., 0
        old_pair = None
        action_count = 0
        for n in range(160):
            duration = engine.requested_interval_seconds
            rates = dict(e=1., i=1. if n < 45 else 4., a=1., b=1., instructions=10.)
            f = frame(clock, duration=duration, rates=rates)
            f['stream_frame_id'] = sequence
            sequence += 1
            new = engine.observe(f)
            if duration == .5:
                half = old_signals.half_second_iie(f)
                policy = old_control.s3.observe(f, half, old_signals.baseline)
                self.assertEqual(new['half_iie'], half)
                self.assertEqual(new['half_policy'], policy)
                if old_pair is None:
                    old_pair = f
                    clock = f['end_seconds']
                    continue
                physical = dict(f, begin_seconds=old_pair['begin_seconds'], rates={
                    p: (old_pair['rates'][p]+f['rates'][p])/2 for p in rates})
                old_pair = None
                common = old_signals.update(physical)
            else:
                physical = f
                common = old_signals.update(f)
                policy = None
            channels, _, joint = old_control.observe(physical, common, old_signals.baseline,
                engine.allocation.cores, engine.allocation.ways, policy_override=policy)
            self.assertEqual(new['signals'], common)
            self.assertEqual(new['joint'], joint)
            if joint['ticket']:
                ticket = joint['ticket']
                classification = None
                if ticket['needs_rf']:
                    begin = f['observed_seconds']+.01
                    classification = Classification(1, begin, begin+1, begin+1.01)
                old_plan = old_control.resolve(ticket, classification.label if classification else None)
                self.assertEqual(engine.resolve(classification), old_plan)
                end = (classification.observed_seconds if classification else f['observed_seconds'])+.1
                action = engine.complete(Allocation(old_plan['to_cores'], old_plan['to_ways']), end)
                old_control.finish(old_plan, action)
                if action:
                    action_count += 1
                    old_signals.intervened(end)
                clock = end
            else:
                clock = f['end_seconds']
        self.assertGreater(action_count, 0)
        self.assertEqual(engine.controller.s3.snapshot(), old_control.s3.snapshot())

    def test_all_joint_table_states_and_resource_requests_match(self):
        class Bank:
            members = {}
        old = self.controller.Joint({}, .2, Bank())
        new = Joint({}, .2, Bank())
        for mode in ('B', 'I', 'C'):
            for e in (False, True):
                for a in (False, True):
                    for i in (False, True, None):
                        self.assertEqual(route(e, a, i, mode), self.controller.route(e, a, i, mode))
        for rf in (0, 1, 2, 3):
            for internal in (False, True):
                for growth in (0., .999, 1., 2.):
                    ticket = dict(needs_rf=True, iie_branch=internal, growth=growth, from_cores=5, from_ways=10)
                    self.assertEqual(old.resolve_resources(ticket, rf), new.resolve_resources(ticket, rf))

    def test_actual_recorded_rates_replay_matches_current_source(self):
        # This checks migration parity on measured inputs, NOT equivalence to historical P99-gated references.
        with gzip.open(ROOT/'output/BC_revision_20261124/BC_evidence.json.gz', 'rt', encoding='utf-8') as source:
            d = json.load(source)
        for run in d['runs'][:3]:
            meta = run['files']['effective_protocol.json']['application']
            eie = tuple(meta['eie_features'])
            # Stage-B records intentionally lack IIE inputs: use an available signal for this parity test.
            cfg = LiasConfig('measured-parity', eie, (eie[0],), LearningConfig(.2),
                auxiliary=AuxiliaryConfig(features=(eie[1], eie[2])))
            engine = LiasEngine(cfg)
            original = self.signals.Signals(eie, [eie[0]], 20, 20, .3, 3)
            count = 0
            for f in run['files']['frames.jsonl']:
                if f.get('signals') and f['full_interval']:
                    self.assertEqual(engine.observe(f, observer=True)['signals'], original.update(f))
                    count += 1
            self.assertGreater(count, 40)


class EngineTests(unittest.TestCase):
    def test_online_reports_cannot_affect_reference(self):
        class Forbidden:
            def __getitem__(self, _):
                raise AssertionError('Report accessed')
        a, b = LiasEngine(configuration()), LiasEngine(configuration())
        for n in range(85):
            f = frame(float(n), rate=1. if n < 45 else 3.)
            self.assertEqual(a.observe(f, observer=True),
                             b.observe(dict(f, report=Forbidden(), p99_ms=100000), observer=True))
        self.assertEqual(a.signals.baseline, {'e': 3., 'i': 3.})

    def test_invalid_or_missing_auxiliary_does_not_poison_primary(self):
        engine = LiasEngine(configuration())
        for n in range(50):
            f = frame(float(n))
            del f['rates']['a']
            result = engine.observe(f, observer=True)
        self.assertTrue(result['signals']['ucl_ready'])
        self.assertEqual(result['channels']['stall2_per_instruction']['state'], 'invalid')
        before = copy.deepcopy(engine.signals.baseline)
        bad = frame(50., full_interval=False)
        engine.observe(bad, observer=True)
        self.assertEqual(before, engine.signals.baseline)

    def trigger(self, cfg=None):
        engine = LiasEngine(cfg or configuration(mode='I'))
        for n in range(40):
            engine.observe(frame(float(n)))
        for n in range(40, 50):
            r = engine.observe(frame(float(n), rate=4.))
            if r['ticket']:
                return engine, r['ticket']
        self.fail('Expected IIE request')

    def test_readback_learning_and_resumption(self):
        engine, ticket = self.trigger()
        plan = engine.resolve()
        self.assertEqual(plan['to_cores'], 4)
        with self.assertRaises(ValueError):
            engine.complete(Allocation(3, 8), 50.)
        self.assertFalse(engine.learning)
        engine.complete(Allocation(4, 8), 50.)
        self.assertEqual(engine.requested_interval_seconds, .5)
        reference_before = copy.deepcopy(engine.signals.baseline)
        for n in range(10):
            result = engine.observe(frame(50+n*.5, duration=.5, rate=4.))
            if n == 0:
                self.assertEqual(reference_before, engine.signals.baseline)
            self.assertIsNone(result['ticket'])
        epoch = engine.controller.s3.epoch
        self.assertEqual(len(epoch['fit']), 10)
        self.assertAlmostEqual(engine.controller.s3.tau, .5*.2+.5*epoch['candidate_tau'])
        self.assertEqual(engine.requested_interval_seconds, 1.)
        result = engine.observe(frame(55., rate=4.))
        self.assertTrue(result['joint']['policy']['ready'])
        self.assertLessEqual(result['joint']['policy']['streak'], 1)

    def test_resource_limits_steps_and_learning_are_configurable(self):
        cfg = configuration(mode='I', resources=ResourceConfig(initial_cores=2, initial_ways=4,
                            max_cores=4, max_ways=8, iie_cpu_step=2),
                            detection=DetectionConfig(iie_confirmation=2),
                            learning=LearningConfig(.2, samples=4, beta=1., quantile=.9))
        engine, ticket = self.trigger(cfg)
        self.assertEqual(ticket['from_cores'], 2)
        self.assertEqual(engine.resolve()['to_cores'], 4)
        engine.complete(Allocation(4, 4), 50.)
        for n in range(4):
            engine.observe(frame(50+n*.5, duration=.5, rate=2.))
        self.assertEqual(engine.controller.s3.tau, engine.controller.s3.epoch['candidate_tau'])
        self.assertFalse(engine.learning)

    def test_fresh_rf_and_class_zero_no_fallback(self):
        # Use the actual state-machine request path with the external-only route.
        cfg = configuration(mode='B', detection=DetectionConfig(reference_samples=3, ucl_window=3,
                             eie_confirmation=1, limit=1.), auxiliary=AuxiliaryConfig(features=('a', 'b'),
                             reference_samples=3, ucl_window=3, confirmation=1))
        engine = LiasEngine(cfg)
        ticket = None
        for n in range(15):
            f = frame(float(n), rate=1. if n < 6 else 3.)
            r = engine.observe(f)
            if r['ticket']:
                ticket = r['ticket']
                break
        self.assertIsNotNone(ticket)
        with self.assertRaises(ValueError):
            engine.resolve(Classification(0, 0., 1., 1.01))
        begin = ticket['trigger_observed_seconds']
        plan = engine.resolve(Classification(0, begin, begin+1, begin+1.01))
        self.assertFalse(plan['changes_resources'])
        self.assertFalse(plan['rf0_fallback_used'])
        with self.assertRaises(ValueError):
            engine.complete(engine.allocation, begin+.5)
        self.assertIsNone(engine.complete(engine.allocation, begin+1.02))
        self.assertFalse(engine.learning)

    def test_overlapping_frames_and_repeated_resolution_are_rejected(self):
        engine = LiasEngine(configuration())
        engine.observe(frame(0.), observer=True)
        with self.assertRaises(ValueError):
            engine.observe(frame(.5), observer=True)
        engine, _ = self.trigger()
        engine.resolve()
        with self.assertRaises(RuntimeError):
            engine.resolve()

    def test_invalid_half_intervals_do_not_enter_learning_or_pair(self):
        engine, _ = self.trigger()
        engine.resolve()
        engine.complete(Allocation(4, 8), 50.)
        engine.observe(frame(50., duration=.5, rate=2.))
        engine.observe(frame(50.5, duration=.5, rate=2., valid=False))
        self.assertEqual(len(engine.controller.s3.epoch['fit']), 1)
        self.assertEqual(engine._pairs, [])
        r = engine.observe(frame(51., duration=.5, rate=2.))
        self.assertNotIn('signals', r)
        r = engine.observe(frame(51.5, duration=.5, rate=2.))
        self.assertIn('signals', r)

    def test_odd_learning_sample_count_resumes_without_a_half_reference(self):
        engine, _ = self.trigger(configuration(mode='I', learning=LearningConfig(.2, samples=3)))
        engine.resolve()
        engine.complete(Allocation(4, 8), 50.)
        for n in range(3):
            engine.observe(frame(50+n*.5, duration=.5, rate=2.))
        self.assertFalse(engine.learning)
        self.assertEqual(engine._pairs, [])
        self.assertEqual(engine.requested_interval_seconds, 1.)
        self.assertIn('signals', engine.observe(frame(51.5, rate=2.)))


class InterfaceTests(unittest.TestCase):
    def test_frozen_forests_match_existing_arrays(self):
        for app in ('xapian', 'moses', 'img-dnn'):
            modeldir = ROOT/'runtime/moving_ref_rf_bic_20261123/models'/app
            meta = json.loads((modeldir/'model_identity.json').read_text(encoding='utf-8'))
            model = RandomForest(modeldir/'rf_arrays.npz', meta['RF_features'], meta['array_sha256'])
            old = load('old_forest', ROOT/'runtime/moving_ref_rf_bic_20261123/rf_inference.py').FrozenRF(modeldir/'rf_arrays.npz')
            x = np.random.default_rng(42).integers(0, 10000000, size=(100, 10))
            labels, proba, _ = old.infer(x)
            for row, label, probabilities in zip(x, labels, proba):
                classification, actual = model.predict(dict(zip(meta['RF_features'], row.tolist())),
                    begin_seconds=0., end_seconds=1., observed_seconds=1.01)
                self.assertEqual(classification.label, int(label))
                self.assertEqual(actual, probabilities.tolist())

    def test_service_applies_only_verified_actions(self):
        class Backend:
            def __init__(self):
                self.n = 0
                self.actual = Allocation(3, 8)
                self.clock = 0.
            def read_allocation(self): return self.actual
            def monotonic(self): return self.clock
            def collect_detection(self, features, interval_seconds):
                f = frame(self.clock, duration=interval_seconds, rate=1. if self.n < 40 else 4.)
                self.clock = f['observed_seconds']
                self.n += 1
                return f
            def apply(self, target): self.actual = target
        backend = Backend()
        service = LiasService(configuration(mode='I'), backend)
        for _ in range(50):
            result = service.step()
            if result.get('action'):
                break
        self.assertEqual(backend.actual, Allocation(4, 8))
        self.assertTrue(service.engine.learning)

        class BadBackend(Backend):
            def apply(self, target):
                # Simulate a command returning without the resources actually changing.
                pass
        service = LiasService(configuration(mode='I'), BadBackend())
        with self.assertRaises(ValueError):
            for _ in range(50):
                service.step()
        self.assertFalse(service.engine.learning)
        self.assertIsNone(service.engine.controller.pending)

    def test_cli_does_not_overwrite_results(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder/'config.json').write_text(json.dumps(configuration().to_dict()))
            (folder/'frames.jsonl').write_text('\n'.join(json.dumps(frame(float(n))) for n in range(45)))
            args = ['replay', str(folder/'config.json'), str(folder/'frames.jsonl'), '--output', str(folder/'out.jsonl')]
            self.assertEqual(main(args), 0)
            output = (folder/'out.jsonl').read_bytes()
            self.assertEqual(len(output.splitlines()), 45)
            self.assertEqual(main(args), 2)
            self.assertEqual(output, (folder/'out.jsonl').read_bytes())


if __name__ == '__main__':
    unittest.main()
