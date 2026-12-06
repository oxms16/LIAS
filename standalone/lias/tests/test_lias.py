"""Portable configuration, engine and integration tests; no historical files."""
import copy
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
