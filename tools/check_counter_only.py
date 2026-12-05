"""Portable counter-only detector/controller checks. Never starts hardware jobs."""
import copy
import importlib.util
import inspect
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ForbiddenReport:
    def __getitem__(self, key):
        raise AssertionError('The online policy accessed an application report')


def frame(n, rate=1., **changes):
    return dict(valid=True, full_interval=True, begin_seconds=float(n),
                end_seconds=n+1., observed_seconds=n+1.01,
                rates={'e': rate, 'i': rate}, **changes)


def worker(directory):
    directory = directory.resolve()
    sys.path.insert(0, str(directory))
    moving = load('moving_signals', directory/'moving_signals.py')
    sys.modules['moving_signals'] = moving
    signals = load('counter_only_signals', directory/'signals_live.py')
    controller_path = directory/'controller.py'
    if not controller_path.exists():
        controller_path = ROOT/'runtime/moving_ref_rf_bic_20261123/controller.py'
    controller = load('counter_only_controller', controller_path)

    class Checks(unittest.TestCase):
        def detector(self):
            return signals.Signals(['e'], ['i'], 20, 20, .3, 3)

        def test_no_report_parameters(self):
            self.assertEqual(list(inspect.signature(signals.Signals.update).parameters), ['self', 'frame'])
            self.assertEqual(list(inspect.signature(moving.admit_reference).parameters), ['frame', 'last_action_end'])

        def test_initialization_and_causal_moving_mean(self):
            detector = self.detector()
            for n in range(20):
                self.assertEqual(detector.update(frame(n))['state'], 'fitting')
            self.assertEqual(detector.baseline, {'e': 1., 'i': 1.})
            observation = detector.update(frame(20, 3.))
            self.assertEqual(observation['reference'], {'e': 1., 'i': 1.})
            self.assertEqual(observation['iie'], 2.)
            self.assertEqual(detector.baseline, {'e': 1.1, 'i': 1.1})
            for n in range(21, 41):
                detector.update(frame(n, 3.))
            self.assertEqual(detector.baseline, {'e': 3., 'i': 3.})

        def test_absence_or_arbitrary_latency_does_not_change_signals(self):
            detectors = [self.detector() for _ in range(5)]
            reports = [None, {}, {'p99_ms': 0., 'completed_since_last_report': 0},
                       {'p99_ms': float('nan'), 'completed_since_last_report': 999}, ForbiddenReport()]
            for n in range(100):
                observations = []
                for detector, report in zip(detectors, reports):
                    sample = frame(n, 1. if n < 45 else 3.)
                    sample['report'] = report
                    observations.append(detector.update(sample))
                self.assertTrue(all(o == observations[0] for o in observations))

        def test_invalid_counts_and_incomplete_intervals_are_rejected(self):
            detector = self.detector()
            bad = [dict(valid=False), dict(full_interval=False), dict(rates={'e': 1.}),
                   dict(rates={'e': math.nan, 'i': 1.}), dict(rates={'e': -1., 'i': 1.}),
                   dict(begin_seconds=2., end_seconds=1.), dict(end_seconds=math.inf),
                   dict(observed_seconds=0.)]
            for changes in bad:
                sample = frame(0)
                sample.update(changes)
                self.assertEqual(detector.update(sample)['state'], 'invalid')
            self.assertEqual(len(detector.reference.samples), 0)

        def test_zero_reference_is_unknown_without_a_floor(self):
            detector = self.detector()
            for n in range(20):
                detector.update(frame(n, 0.))
            self.assertIsNone(detector.update(frame(20, 1.))['iie'])
            self.assertAlmostEqual(detector.update(frame(21, 1.))['iie'], 19.)

        def test_action_boundary_and_half_second_learning(self):
            detector = self.detector()
            for n in range(45):
                detector.update(frame(n))
            before = list(detector.reference.samples)
            detector.intervened(45.25)
            self.assertEqual(detector.update(frame(45, 3.))['state'], 'invalid')
            self.assertEqual(list(detector.reference.samples), before)
            action = dict(id=1, verified=True, changes_resources=True, verified_seconds=45.25,
                          from_cores=3, to_cores=4, from_ways=8, to_ways=8,
                          action_role='counter_triggered')
            state = controller.S3(.5)
            state.intervene(action)
            for n in range(10):
                begin = 45.25 + .5*n
                sample = frame(0, 3., stream_frame_id=n)
                sample.update(begin_seconds=begin, end_seconds=begin+.5, observed_seconds=begin+.51)
                half = detector.half_second_iie(sample)
                policy = state.observe(sample, half, detector.baseline)
                self.assertEqual(policy['phase'], 'learning')
                self.assertFalse(policy['ready'])
                self.assertEqual(len(state.epoch['fit']), n+1)
            self.assertEqual(list(detector.reference.samples), before)
            self.assertEqual(state.epoch['candidate_tau'], 2.)
            self.assertEqual(state.tau, 1.25)
            for n in range(3):
                sample = frame(51+n, 3., stream_frame_id=10+n)
                policy = state.observe(sample, detector.half_second_iie(sample), detector.baseline)
                self.assertEqual(policy['alarm'], n == 2)

        def test_alarm_confirmation_gap_and_routing(self):
            detector = moving.EIE(20, .3, 3, 3, absolute=True, ucl_source='smoothed')
            for _ in range(20):
                detector.update({'e': 0.})
            self.assertFalse(detector.update({'e': 3.})['alarm'])
            self.assertFalse(detector.update({'e': 3.})['alarm'])
            self.assertTrue(detector.update({'e': 3.})['alarm'])
            detector.update({}, adjacent=False)
            self.assertEqual(detector.streak, 0)
            self.assertEqual(controller.route(False, True, None, 'C')[:2], (True, False))
            self.assertEqual(controller.route(True, False, None, 'C')[:2], (False, False))
            self.assertEqual(controller.route(True, False, True, 'C')[:2], (False, True))

    result = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks))
    return result.wasSuccessful()


def adapter_worker(directory):
    directory = directory.resolve()
    sys.path.insert(0, str(directory))
    import numpy as np
    from common import read
    from policy import Monitor
    applications = read(directory/'applications.json')
    from design import cases
    results = []
    for application in ('xapian', 'moses', 'img-dnn'):
        spec = applications[application]
        case = next(c for c in cases(['E'], [application]) if c['variant'] == 'joint')
        traces = []
        for report in (None, ForbiddenReport()):
            monitor = Monitor(spec, case, .1)
            assert 'report' not in inspect.signature(monitor.observe).parameters
            trace, cores, ways = [], 3, 8
            rf_calls = 0
            for n in range(100):
                # Stable initial PCs, a finite request-pressure step, then recovery.
                rates = dict.fromkeys(monitor.events, 1. if n < 45 or n >= 80 else 3.)
                if 45 <= n < 80:
                    rates['resource_stalls.any'] = 30.
                    rates['cycle_activity.stalls_l1d_miss'] = 30.
                sample = dict(stream_frame_id=n, valid=True, full_interval=True,
                              begin_seconds=float(n), end_seconds=n+1.,
                              observed_seconds=n+1.01, rates=rates, report=report)
                observation = monitor.observe(sample, cores, ways)
                ticket = observation.get('joint', {}).get('ticket')
                action = None
                if ticket:
                    rf = None
                    if ticket['needs_rf']:
                        # Exercise the actual unchanged portable forest.
                        rf = int(monitor.forest.predict(np.ones((1, 10)))[0])
                        rf_calls += 1
                    plan = monitor.control.resolve(ticket, rf)
                    if plan['changes_resources']:
                        action = dict(plan, verified=True, verified_seconds=n+1.02)
                        cores, ways = plan['to_cores'], plan['to_ways']
                        monitor.signals.intervened(action['verified_seconds'])
                    monitor.control.finish(plan, action)
                trace.append(dict(observation=observation, action=action, cores=cores, ways=ways))
            traces.append(trace)
            assert rf_calls > 0, 'The trace did not exercise on-demand RF'
        assert traces[0] == traces[1], 'A report payload changed policy state or resource requests'
        assert any(t['action'] for t in traces[0]), 'The synthetic trace did not exercise actuation requests'
        results.append(dict(application=application, frames=len(traces[0]),
                            actions=sum(t['action'] is not None for t in traces[0]), RF_calls=rf_calls))
    print(json.dumps({'adapter': directory.relative_to(ROOT).as_posix(), 'results': results}))


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        raise SystemExit(0 if worker(Path(sys.argv[2])) else 1)
    if len(sys.argv) == 3 and sys.argv[1] == '--adapter':
        adapter_worker(Path(sys.argv[2]))
        return
    copies = sorted(ROOT.glob('runtime/**/moving_signals.py'))
    if not copies:
        raise SystemExit('No detector copies found')
    for path in copies:
        subprocess.run([sys.executable, __file__, '--worker', str(path.parent)], check=True)
    adapters = sorted(ROOT.glob('runtime/**/policy.py'))
    adapters = [p for p in adapters if 'def observe(self, f, cores, ways,' in p.read_text(encoding='utf-8')]
    for path in adapters:
        subprocess.run([sys.executable, __file__, '--adapter', str(path.parent)], check=True)
    print(json.dumps({'detector_copies': len(copies), 'checks_per_copy': 7,
                      'checks_passed': len(copies)*7, 'adapter_copies': len(adapters),
                      'paired_controller_traces': len(adapters)*3, 'hardware_executed': False}))


if __name__ == '__main__':
    main()
