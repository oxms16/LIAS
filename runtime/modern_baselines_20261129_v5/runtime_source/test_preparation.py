"""Offline data-boundary and failure-recovery checks. All hardware I/O is mocked."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from common import HERE, read, save, sha
from design import cases
from calibrate import calibration
from login_selection import DEFAULTS, collector_plan, training_arrays
from audit import formulas
from backend import Application, Resources


class PreparationTests(unittest.TestCase):
    def test_system_snapshot_serializes_without_changing_monitor(self):
        from policy import Monitor, A_FEATURES
        app = read(HERE / 'applications.json')['xapian']
        for stage, variants in [('E', ['EIE+A', 'joint']), ('F', ['EIE+A+RF', 'full'])]:
            for variant in variants:
                monitor = Monitor(app, {'stage': stage, 'variant': variant, 'seed': 7151,
                                        'application': 'xapian'}, app['initial_tau'])
                detector = monitor.control.bank.members['stall2_per_instruction']
                for n in range(45):
                    detector.update({'rates': dict.fromkeys(A_FEATURES + ['instructions'], 100.),
                                     'valid': True, 'begin': n, 'end': n + 1})
                before = (detector.z, list(detector.window), detector.streak, detector.last_end)
                snapshot = monitor.control.snapshot()
                json.dumps(snapshot, allow_nan=False)
                self.assertEqual(snapshot['eie_bank']['stall2_per_instruction']['baseline'], detector.base)
                snapshot['eie_bank']['stall2_per_instruction']['features'].clear()
                self.assertEqual(detector.features, A_FEATURES)
                self.assertEqual(before, (detector.z, list(detector.window), detector.streak, detector.last_end))

    def test_specjbb_does_not_attach_to_bootstrap_shell(self):
        spec = read(HERE / 'applications.json')['specjbb']
        top = ('PID COMMAND COMMAND\n'
               '101 bash bash -c exec java spec.jbb.JBBmain\n'
               '102 java /jdk/bin/java spec.jbb.JBBmain\n')
        with patch('backend.command', return_value=top):
            self.assertEqual(Application(spec, 'test').pids(), [102])

    def setUp(self):
        self.apps = read(HERE / 'applications.json')

    def profile(self, parent, stage='profile', index=0):
        case = cases([stage], ['xapian'])[index]
        folder = parent / case['id']
        folder.mkdir()
        save(folder / 'summary.json', {'case': case, 'status': 'passed', 'ROI_seconds': 0})
        save(folder / 'audit.json', {'passed': True})
        save(folder / 'effective_protocol.json', {'application': self.apps['xapian']})
        save(folder / 'actions.json', [])
        save(folder / 'RF_results.json', [])
        frames, reports = [], []
        for level in case['evaluation_levels']:
            for n in range(level['begin'] + 2, level['end'] - 2):
                frames.append({'kind': 'main', 'valid': True, 'full_interval': True, 'eligible_roi': True,
                    'suppress_detector': False, 'interval_seconds': 1, 'begin_seconds': n, 'end_seconds': n + 1,
                    'signals': {'raw_eie': .1, 'iie': .1 if index == 0 else .3}})
                # Highest level fails the fixed 95% criterion on repeat 1 only.
                reports.append({'observed_seconds': n + .5, 'completed_since_last_report': 100,
                    'p99_ms': 20. if index == 0 and level['percent'] == 100 else 5.})
        save(folder / 'reports.json', reports)
        (folder / 'frames.jsonl').write_text(''.join(json.dumps(f) + '\n' for f in frames))
        return folder

    def selection(self, parent, index=0):
        events = ['event' + str(n) for n in range(12)]
        case = collector_plan(events)['rows'][index]['case']
        case['qps_trace'] = [[0, 600], [40, 1200]]
        folder = parent / case['id']
        folder.mkdir()
        save(folder / 'summary.json', {'case': case, 'status': 'passed'})
        save(folder / 'audit.json', {'passed': True})
        save(folder / 'effective_protocol.json', {'application': self.apps['login'], 'monitor_events': events})
        save(folder / 'actions.json', [])
        save(folder / 'RF_results.json', [])
        save(folder / 'driver_events.json', [{'kind': 'qps', 'observed_seconds': 40, 'qps': 1200}])
        reports, frames = [], []
        for n in range(80):
            reports.append({'id': n, 'observed_seconds': n + .5, 'published_seconds': n + .6,
                'p99_ms': 10. if n % 40 < 20 else 20., 'completed_since_last_report': 100})
            frames.append({'kind': 'main', 'eligible_roi': True, 'suppress_detector': False, 'full_interval': True,
                'valid': True, 'interval_seconds': 1, 'begin_seconds': n, 'end_seconds': n + 1,
                'reference_report_id': n, 'reference_read_seconds': n + 1.01,
                'rates': {event: n + j + .1 for j, event in enumerate(events)}})
        save(folder / 'reports.json', reports)
        (folder / 'frames.jsonl').write_text(''.join(json.dumps(f) + '\n' for f in frames))
        return folder, events

    def test_calibration_uses_highest_level_safe_in_both_repeats(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            result = calibration([self.profile(p, index=n) for n in range(2)])['profiles']['xapian']
            self.assertTrue(result['qualified'])
            self.assertEqual(result['selected_qps'], 4800)
            self.assertEqual(result['tau'], .3)
            self.assertEqual(result['sample_count'], 112)

    def test_baseline_never_produces_IIE_tau(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            result = calibration([self.profile(p, 'baseline', n) for n in range(2)])
            self.assertIsNone(result['profiles']['xapian']['tau'])

    def test_mixed_baseline_profile_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            folders = [self.profile(p), self.profile(p, 'baseline', 1)]
            with self.assertRaisesRegex(ValueError, 'Do not mix baseline/profile'):
                calibration(folders)

    def test_calibration_rejects_duplicate_or_technical_repeats(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = self.profile(Path(temp))
            with self.assertRaisesRegex(ValueError, 'Duplicate calibration folder'):
                calibration([folder, folder])
            summary = read(folder / 'summary.json')
            summary['case']['seed'] = 7151
            save(folder / 'summary.json', summary)
            with self.assertRaisesRegex(ValueError, 'predeclared calibration seeds'):
                calibration([folder])

    def test_calibration_rejects_different_resource_contexts(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            folders = [self.profile(p, index=n) for n in range(2)]
            protocol = read(folders[1] / 'effective_protocol.json')
            protocol['application']['cores'] += 1
            save(folders[1] / 'effective_protocol.json', protocol)
            with self.assertRaisesRegex(ValueError, 'Do not mix baseline/profile'):
                calibration(folders)

    def test_Login_training_keeps_windows_within_level(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            pairs = [self.selection(p, n) for n in range(2)]
            raw, latency, windows, labels, sources = training_arrays([pair[0] for pair in pairs], pairs[0][1], DEFAULTS)
            self.assertEqual(raw.shape, (158, 12))
            self.assertEqual(windows.shape, (142, 60))
            self.assertEqual(set(labels), {0, 1})
            self.assertEqual({s['seed'] for s in sources}, {6801, 6803})
            self.assertEqual(len(latency), len(raw))

    def test_Login_empty_reports_are_excluded_and_break_windows(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)
            pairs = [self.selection(p, n) for n in range(2)]
            reports = read(pairs[0][0] / 'reports.json')
            reports[10]['completed_since_last_report'] = 0
            save(pairs[0][0] / 'reports.json', reports)
            raw, _, windows, _, _ = training_arrays([pair[0] for pair in pairs], pairs[0][1], DEFAULTS)
            self.assertEqual(len(raw), 157)
            self.assertEqual(len(windows), 137)

    def test_Login_rejects_technical_seeds_and_duplicate_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, events = self.selection(Path(temp))
            with self.assertRaisesRegex(ValueError, 'Duplicate selection folder'):
                training_arrays([folder, folder], events, DEFAULTS)
            summary = read(folder / 'summary.json')
            summary['case']['seed'] = 7151
            save(folder / 'summary.json', summary)
            with self.assertRaisesRegex(ValueError, 'predeclared Login training seeds'):
                training_arrays([folder], events, DEFAULTS)

    def test_Login_training_and_raw_audit_reject_future_report(self):
        with tempfile.TemporaryDirectory() as temp:
            folder, events = self.selection(Path(temp))
            reports = read(folder / 'reports.json')
            reports[0]['published_seconds'] = 10
            save(folder / 'reports.json', reports)
            with self.assertRaisesRegex(ValueError, 'published after'):
                training_arrays([folder], events, DEFAULTS)
            frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
            with self.assertRaises(AssertionError):
                formulas(folder, frames, self.apps['login'])

    def test_result_capture_failure_does_not_skip_original_file_restore(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            (out / 'original').mkdir()
            (out / 'original/RPS_NOW').write_text('600\n')
            r = Resources.__new__(Resources)
            r.app, r.out = SimpleNamespace(name='fixture', root='/fixture'), out
            r.created_jni_alias, r.files, r.existed = False, ['RPS_NOW'], {'RPS_NOW': True}
            r.original, r.masks, r.mapping, r.cat = {'HostConfig': {'CpusetCpus': '0-2'}}, {1: '0xff'}, {0: 1}, 'snapshot'
            called = []
            def command(args, **kwargs):
                called.append(args)
                if args[:2] == ['docker', 'cp'] and isinstance(args[2], str) and args[2].startswith('fixture:'):
                    raise OSError('simulated result transfer failure')
                if 'sha256sum' in args:
                    return sha(out / 'original/RPS_NOW') + ' file'
                return 'snapshot'
            with patch('backend.command', side_effect=command), patch('backend.inspect', return_value=r.original), patch(
                    'backend.subprocess.run', return_value=SimpleNamespace(returncode=0)):
                result = r.restore()
            self.assertFalse(result['passed'])  # Incomplete evidence cannot qualify/retry.
            self.assertTrue(any('capture_RPS_NOW' in error for error in result['errors']))
            self.assertTrue(any(args[:3] == ['docker', 'cp', out / 'original/RPS_NOW'] for args in called))
            self.assertTrue(any(args[:2] == ['docker', 'update'] for args in called))

    def test_startup_cleanup_discovers_owned_PID_before_PID_was_recorded(self):
        app = Application(self.apps['login'], 'fixture-owner')
        with patch.object(app, 'pids', side_effect=[[123], [], [], [], []]), patch('backend.subprocess.run',
                return_value=SimpleNamespace(stdout=b'LIAS_REMAINING_OWNER=fixture-owner\0')), patch('backend.command') as command:
            app.terminate_owned(None)
        command.assert_called_once_with(['sudo', '-n', 'kill', '-TERM', '123'])

    def test_cleanup_never_signals_foreign_process(self):
        app = Application(self.apps['login'], 'fixture-owner')
        with patch.object(app, 'pids', return_value=[123]), patch('backend.subprocess.run',
                return_value=SimpleNamespace(stdout=b'LIAS_REMAINING_OWNER=someone-else\0')), patch('backend.command') as command:
            with self.assertRaisesRegex(RuntimeError, 'exact run owner'):
                app.terminate_owned(None)
        command.assert_not_called()

    def test_JNI_read_failure_never_creates_or_claims_alias(self):
        r = Resources.__new__(Resources)
        r.app = SimpleNamespace(name='specjbb', root='/fixture')
        r.created_jni_alias = False
        with patch('backend.subprocess.run', return_value=SimpleNamespace(returncode=125)), patch('backend.command') as command:
            with self.assertRaisesRegex(RuntimeError, 'original JNI alias existence'):
                r.prepare()
        command.assert_not_called()
        self.assertFalse(r.created_jni_alias)

    def test_JNI_creation_timeout_keeps_recovery_owner(self):
        r = Resources.__new__(Resources)
        r.app = SimpleNamespace(name='specjbb', root='/fixture')
        r.created_jni_alias = False
        with patch('backend.subprocess.run', return_value=SimpleNamespace(returncode=1)), patch(
                'backend.command', side_effect=TimeoutError('RPC timed out after alias creation')):
            with self.assertRaises(TimeoutError):
                r.prepare()
        self.assertTrue(r.created_jni_alias)

    def test_preexisting_JNI_alias_is_preserved_even_if_dangling(self):
        r = Resources.__new__(Resources)
        r.app = SimpleNamespace(name='specjbb', root='/fixture')
        r.created_jni_alias = False
        with patch('backend.subprocess.run', return_value=SimpleNamespace(returncode=0)), patch('backend.command') as command:
            r.prepare()
        command.assert_not_called()
        self.assertFalse(r.created_jni_alias)

    def test_staged_execution_never_continues_after_failed_technical_run(self):
        import staged_execution
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'job'
            with patch('staged_execution.print'), patch('staged_execution.subprocess.Popen', return_value=SimpleNamespace(pid=123)), patch(
                    'staged_execution.wait_for_runner', return_value=1) as wait, patch(
                    'staged_execution.supervise') as formal:
                self.assertEqual(staged_execution.run(root), 2)
            self.assertEqual(wait.call_args.args[2], 3600)
            formal.assert_not_called()
            state = read(root / 'status.json')
            self.assertEqual(state['state'], 'needs_attention')
            self.assertEqual(state['phase'], 'login_selection_technical')

    def test_independent_subset_never_schedules_Login(self):
        import staged_execution
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'job'
            with patch('staged_execution.print'), patch('staged_execution.subprocess.Popen', return_value=SimpleNamespace(pid=123)), patch(
                    'staged_execution.wait_for_runner', return_value=1):
                self.assertEqual(staged_execution.run(root, ['xapian', 'moses', 'img-dnn', 'masstree', 'specjbb']), 2)
            rows = read(root / 'profiles_input.json')['rows']
            self.assertEqual(len(rows), 10)
            self.assertFalse(any(r['case']['application'] == 'login' for r in rows))
            self.assertEqual(read(root / 'status.json')['phase'], 'profiles_technical')


if __name__ == '__main__':
    unittest.main(verbosity=2)
