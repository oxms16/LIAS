"""Tests for experimental isolation, temporal scoring and restoration failure gates."""
import copy
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('d_recognition', Path(__file__).with_name('d_recognition.py'))
D = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(D)


def inputs():
    apps, models = {}, {}
    for name, (_, cores, ways, threads) in D.APPS.items():
        apps[name] = {'cores': cores, 'ways': ways, 'threads': threads, 'iie_features': None,
                      'initial_tau': None}
        models[name] = {'RF_features': ['PC' + str(i) for i in range(10)], 'model_sha256': 'original_' + name}
    apps['xapian'] = {'irrelevant': 'retain existing application'}
    return apps, models


def frames(n=120):
    return [{'kind': 'main', 'eligible_roi': True, 'suppress_detector': False,
             'valid': True, 'full_interval': True, 'interval_seconds': 1.,
             'begin_seconds': float(t), 'end_seconds': float(t + 1), 'stream_frame_id': t,
             'events': {'PC': {'count': 1}}, 'prediction': 3} for t in range(n)]


class DProtocolTests(unittest.TestCase):
    def test_three_apps_fixed_original_config_and_no_tau_dependency(self):
        apps, models = inputs()
        saved = copy.deepcopy(apps)
        rows = D.make_rows(apps, models)
        self.assertEqual(len(rows), 36)
        self.assertEqual(len({v['case']['id'] for v in rows}), 36)
        self.assertEqual({v['case']['application'] for v in rows}, set(D.APPS))
        self.assertEqual({v['case']['seed'] for v in rows}, set(D.SEEDS))
        self.assertEqual(apps, saved)
        self.assertTrue(all(v['tau0'] is None and v['application']['iie_features'] is None for v in rows))
        for r in rows:
            c = r['case']
            self.assertEqual(c['stage'], 'selection')
            self.assertEqual(c['qps_trace'], [[0, D.APPS[c['application']][0]]])
            self.assertEqual(c['ground_truth'], D.LABELS[c['external']])
            self.assertEqual(c['expected_requests'], c['qps_trace'][0][1] * 120)

    def test_technical_twelve_match_formal_inputs_but_not_seeds(self):
        rows = D.make_rows(*inputs())
        technical = D.technical_rows(rows)
        self.assertEqual(len(technical), 12)
        self.assertEqual({r['case']['seed'] for r in technical}, {7151})
        self.assertEqual({D.fingerprint(r) for r in rows}, {D.fingerprint(r) for r in technical})
        self.assertTrue(all(r['case']['seed'] in D.SEEDS for r in rows))
        changed = copy.deepcopy(rows[0])
        changed['case']['selection_events'].reverse()
        self.assertNotEqual(D.fingerprint(changed), D.fingerprint(rows[0]))

    def test_first_thirty_fixed_window_not_prediction_filtered(self):
        fs = frames()
        fs[40]['valid'] = False
        chosen, window = D.select_frames(list(reversed(fs)), 0, 30, 90, 'cpu')
        self.assertEqual([f['stream_frame_id'] for f in chosen], list(range(41, 71)))
        self.assertEqual(window['begin_seconds'], 40)
        self.assertEqual(window['end_seconds'], 75)
        self.assertTrue(all(f['prediction'] == 3 for f in chosen))

    def test_actual_ready_not_nominal_pressure_start_controls_window(self):
        chosen, window = D.select_frames(frames(), 0, 33.25, 92, 'cache')
        self.assertEqual(window['begin_seconds'], 43.25)
        self.assertEqual(chosen[0]['stream_frame_id'], 44)
        self.assertEqual(chosen[-1]['stream_frame_id'], 73)
        with self.assertRaisesRegex(ValueError, 'remain live'):
            D.select_frames(frames(), 0, 33.25, 77, 'cache')
        with self.assertRaisesRegex(ValueError, 'ready witness'):
            D.select_frames(frames(), 0, None, 90, 'cpu')

    def test_none_label_does_not_depend_on_latency_or_supplied_ready(self):
        chosen, window = D.select_frames(frames(), 0, 900, None, 'none')
        self.assertEqual(window['begin_seconds'], 40)
        self.assertEqual(chosen[0]['stream_frame_id'], 40)
        self.assertEqual(chosen[-1]['stream_frame_id'], 69)

    def test_no_expanding_window_for_missing_or_partial_intervals(self):
        fs = frames()
        for t in range(40, 46):
            fs[t]['valid'] = False
        with self.assertRaisesRegex(ValueError, 'Only 29 valid'):
            D.select_frames(fs, 0, 30, 90, 'memory')
        fs = frames()
        for t in range(40, 46):
            fs[t]['interval_seconds'] = .5
        with self.assertRaises(ValueError):
            D.select_frames(fs, 0, 30, 90, 'memory')

    def test_wrong_predictions_retained_and_full_four_class_metrics(self):
        result = D.metrics([0, 0, 1, 2, 3], [1, 1, 1, 2, 2])
        self.assertEqual(result['confusion_matrix'][0][1], 2)
        self.assertEqual(result['accuracy'], .4)
        self.assertEqual(result['balanced_accuracy'], .5)
        self.assertEqual(sum(v['support'] for v in result['per_class']), 5)
        self.assertAlmostEqual(result['macro_F1'], (.5 + 2 / 3) / 4)

    def test_pressure_cleanup_restores_cos3_before_return_and_retains_failure(self):
        class FakeThread:
            def join(self, timeout):
                pass
            def is_alive(self):
                return False
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            row = D.make_rows(*inputs())[0]
            driver = D.PressureDriver(row['case'], None, None, None, 0, out)
            driver.thread = FakeThread()
            driver.cos3_mask, driver.cos3_touched = '0xfffff', True
            D.save(out / 'pressure_original_CAT.json', {'CAT': 'exact original CAT'})
            calls = []
            def command(args, **kwargs):
                calls.append(args)
                if args[:2] == ['docker', 'ps']:
                    return ''
                if args[-1] == '-s':
                    return 'exact original CAT'
                return ''
            common = types.SimpleNamespace(command=command, inspect=lambda _: None)
            with patch.dict(sys.modules, {'common': common}):
                driver.stop()
                driver.stop()
            result = D.read(out / 'pressure_restoration.json')
            self.assertTrue(result['passed'])
            self.assertEqual(calls[0][-1], 'llc@0:3=0xfffff')
            self.assertEqual(len([c for c in calls if c[-1] == 'llc@0:3=0xfffff']), 1)

            driver = D.PressureDriver(row['case'], None, None, None, 0, out)
            driver.thread = FakeThread()
            driver.cos3_mask, driver.cos3_touched = '0xfffff', True
            def broken(args, **kwargs):
                if args[-1] == '-s':
                    return 'wrong CAT'
                return ''
            with patch.dict(sys.modules, {'common': types.SimpleNamespace(command=broken, inspect=None)}):
                with self.assertRaisesRegex(RuntimeError, 'CAT_or_container_restore'):
                    driver.stop()
                self.assertFalse(D.read(out / 'pressure_restoration.json')['passed'])
                with self.assertRaises(RuntimeError):
                    driver.stop()

    def test_only_bounded_known_engineering_failures_can_retry(self):
        ok = {'passed': True, 'errors': []}
        self.assertTrue(D.recovery_allowed(1, 0, 'owned_perf_process_exit', ok, True))
        self.assertTrue(D.recovery_allowed(1, 1, 'transient_docker_read_failure', ok, True))
        self.assertFalse(D.recovery_allowed(1, 2, 'owned_perf_process_exit', ok, True))
        self.assertFalse(D.recovery_allowed(2, 0, 'owned_perf_process_exit', ok, True))
        self.assertFalse(D.recovery_allowed(1, 0, None, ok, True))
        self.assertFalse(D.recovery_allowed(1, 0, 'low_accuracy', ok, True))
        self.assertFalse(D.recovery_allowed(1, 0, 'owned_perf_process_exit', {}, True))
        self.assertFalse(D.recovery_allowed(1, 0, 'owned_perf_process_exit', ok, False))
        self.assertFalse(D.recovery_allowed(1, 0, 'owned_perf_process_exit',
                                           {'passed': True, 'errors': ['COS3 changed']}, True))


if __name__ == '__main__':
    unittest.main()
