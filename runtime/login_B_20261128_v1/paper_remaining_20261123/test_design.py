"""Local correctness checks with fixtures; never invoke Docker, perf, or allocation."""
import copy
import importlib.util
import json
import math
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from common import HERE, feature_identity, read, save, verify_vendor
from design import cases, expected_requests
from policy import Monitor
from run import input_fingerprint, plan, resolve, technical_subset
from audit import formulas, native_work
from calibrate import calibration
from analyze import summarize
from counter_sampling_replay import signal_rows
from login_selection import DEFAULTS, collector_plan, select, training_arrays
from supervise import recovery_reason, supervise, wait_for_runner


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.apps = read(HERE / 'applications.json')

    def test_matrix_and_completed_BIC_exclusion(self):
        rows = cases()
        self.assertEqual(Counter(c['stage'] for c in rows), {'B': 54, 'C': 18, 'E': 54, 'F': 27})
        self.assertEqual(len({c['id'] for c in rows}), 153)
        self.assertEqual({c['application'] for c in rows if c['stage'] == 'C'}, set(self.apps))
        self.assertFalse(any('traffic_cpu' in c['id'] or 'evaluation_xapian' in c['id'] for c in rows))

    def test_no_QPS_downshift_and_request_integrals(self):
        for c in cases() + cases(['profile', 'baseline']):
            self.assertTrue(all(a[1] <= b[1] for a, b in zip(c['qps_trace'], c['qps_trace'][1:])))
            self.assertEqual(c['expected_requests'], expected_requests(c['qps_trace'], c['end_seconds']))
        with self.assertRaises(AssertionError):
            expected_requests([[0, 600], [90, 1800], [180, 600]], 240)

    def test_paired_SEEDS_and_variant_order(self):
        grouped = {}
        for c in cases(['E']):
            grouped.setdefault((c['application'], c['BE'], c['seed']), []).append(c)
        self.assertEqual(len(grouped), 27)
        for pair in grouped.values():
            self.assertEqual({c['variant'] for c in pair}, {'EIE+A', 'joint'})
            self.assertEqual(pair[0]['qps_trace'], pair[1]['qps_trace'])
            self.assertEqual(pair[0]['expected_requests'], pair[1]['expected_requests'])

    def test_frozen_dependencies_and_original_RF(self):
        self.assertEqual(verify_vendor(), 18)
        for app in ('xapian', 'moses', 'img-dnn'):
            self.assertTrue((HERE / 'models' / app / 'RF_candidate.joblib').exists())

    def test_Login_missing_features_never_silently_replaced(self):
        case = next(c for c in cases(['C']) if c['application'] == 'login')
        apps = copy.deepcopy(self.apps)
        apps['login']['iie_features'] = None
        _, _, _, errors = resolve(case, apps, {})
        self.assertTrue(any('Missing original IIE' in e for e in errors))
        with self.assertRaisesRegex(ValueError, 'Missing original IIE'):
            Monitor(apps['login'], case, .1)
        baseline = next(c for c in cases(['baseline']) if c['application'] == 'login')
        self.assertFalse(Monitor(self.apps['login'], baseline, None).full)

    def test_independent_calibration_context_required(self):
        case = cases(['C'], ['xapian'])[0]
        profile = {'qualified': True, 'tau': .5, 'safe_qps': [1200], 'reference_qps': 600,
                   'feature_identity': feature_identity(self.apps['xapian'])}
        _, _, _, errors = resolve(case, self.apps, {'profiles': {'xapian': profile}})
        self.assertIn('Calibration reference QPS differs from the evaluation protocol', errors)
        profile['reference_qps'] = 1200
        _, _, tau, errors = resolve(case, self.apps, {'profiles': {'xapian': profile}})
        self.assertFalse(errors)
        self.assertEqual(tau, .5)
        profile['tau'] = None
        self.assertTrue(resolve(case, self.apps, {'profiles': {'xapian': profile}})[3])

    def test_baseline_is_selected_before_formal_BE(self):
        case = cases(['B'], ['xapian'])[0]
        registry = {'profiles': {'xapian': {'qualified': True, 'safe_qps': [600, 1200, 2400],
            'feature_identity': feature_identity(self.apps['xapian'])}}}
        resolved, _, _, errors = resolve(case, self.apps, registry)
        self.assertFalse(errors)
        self.assertEqual(resolved['qps_trace'], [[0, 1200]])
        self.assertEqual(resolved['expected_requests'], 144000)
        self.assertEqual(case['qps_trace'], [[0, 1800]])

    def test_fixed_resource_groups_have_no_controller(self):
        for stage in ('B', 'C', 'profile', 'baseline'):
            c = cases([stage], ['xapian'])[0]
            monitor = Monitor(self.apps['xapian'], c, .7)
            self.assertIsNone(monitor.control)
            self.assertIsNone(monitor.forest)

    def test_F_off_and_composition(self):
        rows = cases(['F'], ['xapian'])
        off = next(c for c in rows if c['variant'] == 'off')
        full = next(c for c in rows if c['variant'] == 'full')
        eie = next(c for c in rows if c['variant'] == 'EIE+A+RF')
        self.assertTrue(Monitor(self.apps['xapian'], off, .7).off)
        self.assertLess(len(Monitor(self.apps['xapian'], eie, .7).events), len(Monitor(self.apps['xapian'], full, .7).events))
        self.assertIsNone(Monitor(self.apps['xapian'], off, .7).forest)

    def test_EIE_only_monitor_keeps_EIE_observation_and_growth(self):
        case = next(c for c in cases(['F'], ['xapian']) if c['variant'] == 'EIE+A+RF')
        monitor = Monitor(self.apps['xapian'], case, .7)
        for n in range(40):
            rates = {event: 1. for event in monitor.events}
            f = {'stream_frame_id': n, 'valid': True, 'full_interval': True, 'begin_seconds': n, 'end_seconds': n+1, 'rates': rates}
            r = {'observed_seconds': n+.5, 'completed_since_last_report': 100, 'p99_ms': 5.}
            obs = monitor.observe(f, 3, 8)
        self.assertEqual(obs['signals']['state'], 'observed')
        self.assertIsNone(obs['signals']['iie'])
        self.assertIn('original10', monitor.control.previous)

    def test_qualification_covers_inputs_and_ignores_seed_only(self):
        item = plan(['E'], ['xapian'], {})[0]
        technical = technical_subset([item])[0]
        self.assertEqual(input_fingerprint(item), input_fingerprint(technical))
        changed = copy.deepcopy(item)
        changed['tau0'] += .01
        self.assertNotEqual(input_fingerprint(item), input_fingerprint(changed))
        self.assertEqual(len(technical_subset(plan(['B', 'C', 'E', 'F'], None, {}))), 51)

    def test_EIE_only_audit_does_not_infer_IIE_from_shared_counters(self):
        for app in ['xapian', 'moses', 'img-dnn']:
            for stage, variant in [('F', 'EIE+A+RF'), ('B', 'EIE')]:
                case = next(c for c in cases([stage], [app]) if c['variant'] == variant)
                spec = self.apps[app]
                monitor = Monitor(spec, case, spec['initial_tau'])
                frames, reports = [], []
                for n in range(55):
                    f = dict(stream_frame_id=n, kind='main', valid=True, full_interval=True,
                        eligible_roi=True, suppress_detector=False, begin_seconds=n,
                        end_seconds=n+1, interval_seconds=1, observed_seconds=n+1.01,
                        rates=dict.fromkeys(monitor.events, 1.), reference_report_id=n,
                        reference_read_seconds=n+1.02)
                    r = dict(id=n, observed_seconds=n+.5, published_seconds=n+.51,
                             p99_ms=spec['qos_ms']/2, completed_since_last_report=100)
                    f.update(monitor.observe(f, spec['cores'], spec['ways']))
                    frames.append(f)
                    reports.append(r)
                with tempfile.TemporaryDirectory() as temp:
                    folder = Path(temp)
                    save(folder / 'case.json', case)
                    save(folder / 'effective_protocol.json', {'application': spec, 'monitor_events': monitor.events})
                    save(folder / 'reports.json', reports)
                    save(folder / 'actions.json', [])
                    self.assertEqual(formulas(folder, frames, spec), 55)
                    frames[-1]['signals']['iie'] = .01
                    with self.assertRaises(AssertionError):
                        formulas(folder, frames, spec)

    def test_planning_does_not_invoke_hardware(self):
        with patch('common.command', side_effect=AssertionError('hardware called')):
            self.assertEqual(len(plan(['B', 'C', 'E', 'F'], None, {})), 153)

    def test_independent_formula_audit_of_adapter_trace(self):
        case = cases(['C'], ['xapian'])[0]
        spec = self.apps['xapian']
        monitor = Monitor(spec, case, .7)
        frames, reports = [], []
        for n in range(55):
            rates = {event: (1. if n < 45 else 3.) for event in monitor.events}
            f = {'stream_frame_id': n, 'kind': 'main', 'valid': True, 'full_interval': True,
                 'eligible_roi': True, 'suppress_detector': False, 'begin_seconds': n,
                 'end_seconds': n + 1, 'interval_seconds': 1, 'observed_seconds': n + 1.01, 'rates': rates}
            r = {'id': n, 'observed_seconds': n + .5, 'published_seconds': n + .51,
                 'p99_ms': 5., 'completed_since_last_report': 100}
            f.update(reference_report_id=n, reference_read_seconds=n+1.02)
            f.update(monitor.observe(f, 3, 8))
            reports.append(r)
            frames.append(f)
        self.assertTrue(frames[47]['iie_policy']['alarm'])
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            save(p / 'effective_protocol.json', {'application': spec, 'monitor_events': monitor.events})
            save(p / 'reports.json', reports)
            save(p / 'actions.json', [])
            self.assertEqual(formulas(p, frames, spec), 55)
            frames[-1]['signals']['iie'] += 1
            with self.assertRaises(AssertionError):
                formulas(p, frames, spec)

    def test_completed_BE_work_and_overlap_are_checked(self):
        case = cases(['E'], ['xapian'])[0]
        case['BE'] = 'FM'
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            save(p / 'BE_final_state.json', {'Running': False, 'ExitCode': 0, 'OOMKilled': False})
            save(p / 'time_origin.json', {'monotonic_seconds': 100})
            save(p / 'summary.json', {'ROI_seconds': 0, 'LC_exit_seconds': 240})
            save(p / 'driver_events.json', [{'kind': 'qps', 'observed_seconds': 90}])
            metrics = {'begin_monotonic_ns': 160000000000, 'end_monotonic_ns': 200000000000, 'wall_seconds': 40., 'exit_code': 0}
            (p / 'BE.log').write_text('transaction number is 250000\nLIAS_BE_METRICS ' + json.dumps(metrics) + '\n')
            result = native_work(p, case)
            self.assertEqual(result['throughput'], 6250.)
            self.assertEqual(result['unit'], 'transactions/s')
            save(p / 'driver_events.json', [{'kind': 'qps', 'observed_seconds': 110}])
            with self.assertRaisesRegex(AssertionError, 'BE must cover'):
                native_work(p, case)

    def test_paired_analysis_uses_run_level_units(self):
        rows = [dict(case=str(v), stage='E', application='xapian', BE='FM', variant=v, seed=1,
                     P99_ms=p, BE_throughput=t, BE_unit='transactions/s') for v, p, t in [('EIE+A', 10., 100.), ('joint', 5., 120.)]]
        answer = summarize(rows)
        self.assertEqual(answer['same_seed_pairs'][0]['P99_change_percent'], -50.)
        self.assertEqual(answer['same_seed_pairs'][0]['BE_throughput_ratio'], 1.2)

    def test_actual_sampling_is_never_synthesized(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            save(p / 'summary.json', {'status': 'passed', 'case': {'id': 'evaluation_test'}, 'actions': [], 'RF_calls': 0})
            save(p / 'effective_protocol.json', {'eie_features': ['e'], 'iie_features': ['i']})
            frames = []
            reports = []
            for n in range(45):
                frames.append({'kind': 'main', 'valid': True, 'full_interval': True, 'eligible_roi': True,
                    'suppress_detector': False, 'begin_seconds': n*2, 'end_seconds': n*2+2, 'interval_seconds': 2,
                    'rates': {'e': 1., 'i': 1.}, 'events': {'e': {}, 'i': {}}})
                reports.append({'observed_seconds': n*2+1, 'completed_since_last_report': 100, 'p99_ms': 1.})
            save(p / 'reports.json', reports)
            (p / 'frames.jsonl').write_text(''.join(json.dumps(f)+'\n' for f in frames))
            rows, _, interval = signal_rows(p, 1, 10, 2000)
            self.assertEqual(interval, 2000)
            self.assertIsNotNone(rows[-1]['iie'])
            with self.assertRaisesRegex(ValueError, 'actual recorded interval'):
                signal_rows(p, 1, 10, 1000)
            with self.assertRaisesRegex(ValueError, 'manufacture missing PCs'):
                signal_rows(p, 2, 10, 2000)

    def test_Login_selection_has_independent_data_and_no_controller(self):
        candidates = ['event' + str(n) for n in range(12)]
        result = collector_plan(candidates)
        self.assertEqual({r['case']['seed'] for r in result['rows']}, {6801, 6803})
        self.assertTrue({6801, 6803}.isdisjoint({6501, 6503, 6505}))
        monitor = Monitor(self.apps['login'], result['rows'][0]['case'], None)
        self.assertTrue(monitor.raw_only)
        self.assertIsNone(monitor.control)
        self.assertIsNone(monitor.forest)
        self.assertTrue(set(candidates) <= set(monitor.events))

    def test_Login_original_intersection_and_cluster_representatives(self):
        import numpy as np
        random = np.random.default_rng(42)
        raw = random.random((120, 14))
        latency = 20 * raw[:, 0] + raw[:, 1]
        windows = np.repeat(raw, 5, axis=1)
        labels = (latency > 10).astype(int)
        events = ['event' + str(n) for n in range(14)]
        config = {**DEFAULTS, 'clusters': 5, 'RF_trees': 20}
        result = select(raw, latency, windows, labels, events, config)
        self.assertEqual(len(result['iie_features']), 5)
        scores = {row['event']: row['score'] for row in result['RF_rank']}
        for event in result['iie_features']:
            cluster = result['cluster_membership'][event]
            members = [e for e, c in result['cluster_membership'].items() if c == cluster]
            self.assertEqual(scores[event], max(scores[e] for e in members))
        self.assertTrue(set(result['iie_features']) <= set(result['intersection']))

    def test_Login_selection_rejects_evaluation_records(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            save(p / 'summary.json', {'status': 'passed', 'case': {'stage': 'C', 'application': 'login'}})
            save(p / 'audit.json', {'passed': True})
            with self.assertRaisesRegex(ValueError, 'Only independently audited Login selection'):
                training_arrays([p], ['e'], DEFAULTS)

    def test_supervision_never_retries_performance_deadline_or_unknown_errors(self):
        restored, exited = {'passed': True, 'cleanup_errors': []}, {'pmu_restored': True}
        for failure in [None, {'type': 'TimeoutError', 'message': 'LC run deadline', 'censored_at_deadline': True},
                        {'type': 'RuntimeError', 'message': 'Native BE exited unsuccessfully'},
                        {'type': 'RuntimeError', 'message': 'Fresh RF interval timed out'},
                        {'type': 'ValueError', 'message': 'source identity mismatch'}]:
            self.assertIsNone(recovery_reason({'failure': failure}, restored, exited))

    def test_supervision_requires_full_restoration(self):
        summary = {'failure': {'type': 'RuntimeError', 'message': 'Main perf session exited while LC active'}}
        self.assertEqual(recovery_reason(summary, {'passed': True}, {'pmu_restored': True}), 'owned_perf_process_exit')
        self.assertIsNone(recovery_reason(summary, {'passed': False}, {'pmu_restored': True}))
        self.assertIsNone(recovery_reason(summary, {'passed': True, 'cleanup_errors': ['owned process retained']}, {'pmu_restored': True}))
        self.assertIsNone(recovery_reason(summary, {'passed': True}, {'pmu_restored': False}))

    def test_supervision_docker_read_recovery_is_not_write_recovery(self):
        restored, exited = {'passed': True}, {'pmu_restored': True}
        for command in [['docker', 'inspect', 'LC'], ['docker', 'exec', 'LC', 'cat', 'latency.txt']]:
            self.assertEqual(recovery_reason({'failure': {'type': 'TimeoutExpired', 'command': command}}, restored, exited),
                             'transient_docker_read_failure')
        self.assertIsNone(recovery_reason({'failure': {'type': 'CalledProcessError',
            'command': ['docker', 'update', '--cpuset-cpus=0-2', 'LC']}}, restored, exited))

    def test_supervision_preserves_success_and_failed_attempts_on_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'watch'
            qualification = Path(temp) / 'qualification.json'
            save(qualification, {'passed': True, 'source_identity': {}})
            rows = [{'case': {'id': name, 'seed': 7}, 'input_blockers': []} for name in ['A', 'B']]
            launches = []
            class Process:
                def __init__(self, code):
                    self.returncode = code
                    self.pid = 12345
                def poll(self):
                    return self.returncode
                def wait(self, timeout):
                    return self.returncode
            def launch(command, **kwargs):
                inp = Path(command[command.index('--resolved-input') + 1])
                out = Path(command[command.index('--out') + 1])
                selected = read(inp)['rows']
                launches.append([row['case']['id'] for row in selected])
                out.mkdir()
                names = ['A'] if len(launches) == 1 else ['B']
                for name in names:
                    folder = out / name
                    folder.mkdir()
                    save(folder / 'summary.json', {'status': 'passed'})
                    save(folder / 'audit.json', {'passed': True})
                save(out / 'completed.json', names)
                save(out / 'exit.json', {'pmu_restored': True, 'complete': len(launches) > 1})
                if len(launches) == 1:
                    failed = out / 'B'
                    failed.mkdir()
                    save(failed / 'summary.json', {'status': 'failed', 'failure': {
                        'type': 'TimeoutExpired', 'command': ['docker', 'inspect', 'LC']}})
                    save(failed / 'restoration.json', {'passed': True, 'cleanup_errors': []})
                    return Process(1)
                return Process(0)
            with patch('supervise.source_identity', return_value={}), patch('supervise.subprocess.Popen', side_effect=launch), patch('supervise.time.sleep'):
                self.assertEqual(supervise(rows, root, qualification), 0)
            self.assertEqual(launches, [['A', 'B'], ['B']])
            self.assertEqual(len(read(root / 'failed_attempts.json')), 1)
            self.assertEqual(len(read(root / 'completed_cases.json')), 2)
            self.assertTrue((root / 'segment_001/B/summary.json').exists())

    def test_supervision_uses_half_hour_or_hour_wait_without_short_polling(self):
        import inspect
        import subprocess
        self.assertEqual(inspect.signature(supervise).parameters['poll_seconds'].default, 3600)
        for interval in (1800, 3600):
            waits, inspections = [], []
            class Process:
                def wait(self, timeout):
                    waits.append(timeout)
                    if len(waits) == 1:
                        raise subprocess.TimeoutExpired('test-runner', timeout)
                    return 0
            self.assertEqual(wait_for_runner(Process(), lambda: inspections.append(1), interval), 0)
            self.assertEqual(waits, [interval, interval])
            self.assertEqual(len(inspections), 2)
        with self.assertRaisesRegex(ValueError, '30 or 60 minutes'):
            supervise([], Path('unused-watch-path'), Path('unused-qualification'), poll_seconds=60)


if __name__ == '__main__':
    unittest.main(verbosity=2)
