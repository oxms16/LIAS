"""Verify local preparation and write readiness evidence; never contact the server."""
import hashlib
import io
import json
import unittest
import zipfile
from collections import Counter
from unittest.mock import patch
from common import HERE, read, save, sha, verify_vendor
from run import plan, source_identity


def verify():
    frozen = HERE.parent / 'strategy_freeze_20261123'
    manifest = read(frozen / 'manifest.json')
    archive = frozen / 'source_snapshot.zip'
    if sha(archive) != manifest['archive_sha256']:
        raise ValueError('Frozen source archive identity changed')
    with zipfile.ZipFile(archive) as source:
        for name, digest in manifest['files'].items():
            if hashlib.sha256(source.read(name)).hexdigest() != digest:
                raise ValueError('Frozen source member identity changed: ' + name)
    dependencies = verify_vendor()
    old_bundles = {}
    for version in range(1, 5):
        identity_file = 'bundle_identity.json' if version == 1 else f'bundle_identity_v{version}.json'
        identity = read(HERE / identity_file)
        path = HERE.parent / f'paper_remaining_20261123_source_v{version}.zip'
        if sha(path) != identity['sha256']:
            raise ValueError('Previously delivered source bundle changed: ' + str(version))
        old_bundles[str(version)] = identity['sha256']
    python_files = sorted(list(HERE.glob('*.py')) + list((HERE / 'vendor').glob('*.py')))
    for path in python_files:
        compile(path.read_text(encoding='utf-8-sig'), str(path), 'exec')
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name)
                               for name in ('test_design', 'test_preparation'))
    log = io.StringIO()
    # An unmocked subprocess is a failing local check, never an actual command.
    with patch('subprocess.run', side_effect=AssertionError('Offline checks forbid external commands')), patch(
            'subprocess.Popen', side_effect=AssertionError('Offline checks forbid external processes')):
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    if not result.wasSuccessful():
        save(HERE / 'local_check_report.json', {'status': 'LOCAL_CHECK_FAILED', 'unit_test_log': log.getvalue(),
            'new_hardware_runs': 0, 'remote_commands_this_verification': 0})
        raise AssertionError(log.getvalue())

    registry = read(HERE / 'existing_calibration_registry.json')
    rows = plan(['B', 'C', 'E', 'F'], None, registry)
    stages = {}
    for stage in ('B', 'C', 'E', 'F'):
        selected = [row for row in rows if row['case']['stage'] == stage]
        stages[stage] = {'planned': len(selected), 'inputs_resolved': sum(not r['input_blockers'] for r in selected),
            'blocked_by_input': sum(bool(r['input_blockers']) for r in selected),
            'hardware_qualified': False, 'execution_started': False}
    save(HERE / 'planned_matrix.json', {'rows': rows, 'hardware_started': False})
    profiles = plan(['profile'], None, {})
    save(HERE / 'pending_profile_matrix.json', {'rows': profiles, 'runs': len(profiles),
        'role': 'Independent_matched_reference_calibration_not_system_evaluation', 'hardware_started': False,
        'Login_dependency': 'Freeze independent Login IIE selection, then regenerate this matrix before qualification'})
    preparation = {'status': 'LOCAL_PREPARATION_VERIFIED_HARDWARE_PENDING', 'date': '2026-11-23',
        'remote_commands_this_verification': 0, 'hardware_runs_started': 0,
        'stages': stages, 'formal_cases': len(rows), 'formal_stage_counts': dict(Counter(r['case']['stage'] for r in rows)),
        'Login': {'candidate_PCs': len(read(HERE / 'login_selection_matrix.json')['rows'][0]['case']['selection_events']),
            'independent_training_seeds': [6801, 6803], 'evaluation_seeds': [6501, 6503, 6505],
            'real_training_data_available': False, 'final_PCs_selected': False,
            'fixture_results_are_not_training_data': True},
        'calibration': {'existing_registry_sha256': sha(HERE / 'existing_calibration_registry.json'),
            'matched_profile_designs': len(profiles), 'samples_are_real_only_after_hardware_collection': True,
            'baseline_and_IIE_profiles_cannot_be_pooled': True},
        'cleanup': {'fixture_checked': ['result_capture_failure_still_restores_original_files',
            'startup_without_recorded_PID_discovers_owned_process', 'foreign_process_never_signaled',
            'JNI_read_failure_and_creation_timeout'], 'remote_drain_performed': False},
        'audit': {'raw_only_Login_report_causality_checked': True,
            'existing_BIC90_raw_audit_repeated': False, 'frozen_snapshot_members_verified': len(manifest['files']),
            'frozen_dependencies_verified': dependencies},
        'next_hardware_action': 'Wait for user confirmation after current remote batch ends',
        'inspection_seconds': 3600, 'supervisor_started': False}
    save(HERE / 'offline_validation_20261123.json', preparation)
    report = {'status': 'CODE_LOCAL_CHECKS_PASSED_NOT_HARDWARE_QUALIFIED', 'unit_tests': result.testsRun,
        'tested_source_identity': source_identity(),
        'python_files_compiled': len(python_files), 'formal_matrix_cases': len(rows),
        'frozen_original_files_unchanged': len(manifest['files']), 'old_source_bundle_hashes': old_bundles,
        'new_hardware_runs': 0, 'remote_commands_this_verification': 0, 'supervision_started': False,
        'awaiting_user_hardware_start_signal': True, 'local_only_checks': True,
        'subprocess_guard': 'All external processes/commands blocked except explicit test fixtures',
        'supervision_policy': {'poll_seconds': 3600, 'supported_poll_seconds': [1800, 3600],
            'engineering_retries_per_case_max': 2, 'original_attempts_retained': True,
            'completed_cases_not_repeated': True, 'performance_or_classification_retry': False},
        'unit_test_log': log.getvalue()}
    save(HERE / 'local_check_report.json', report)
    return {'tests_passed': result.testsRun, 'formal_cases': len(rows), 'stages': stages,
            'remote_commands': 0, 'hardware_runs_started': 0}


if __name__ == '__main__':
    print(json.dumps(verify(), ensure_ascii=False))
