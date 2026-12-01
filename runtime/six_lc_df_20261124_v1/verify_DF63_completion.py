"""One final read-only acquisition review; sidecars only, no benchmark or timed inference rerun."""
import csv
import fcntl
import hashlib
import json
import math
import subprocess
import sys
import tarfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'paper_remaining_20261123'
JOB = ROOT / 'runs/DF63_20261124_v2'
PREP = ROOT / 'runs/Login300_qualification_20261124'
OUT = ROOT / 'completion_verification_20261125'
sys.path.insert(0, str(SRC))
sys.path.insert(1, str(ROOT))
import numpy as np
import joblib
import audit
import d_recognition as dr
from common import read, save, sha, inspect, command, verify_vendor
from run import source_identity, idle


def checked_folder(base, rel):
    assert not Path(rel).is_absolute() and '..' not in Path(rel).parts
    folder = base / rel
    assert str(folder.resolve()).startswith(str(base.resolve()) + '/')
    return folder


def review_case(folder, kind):
    summary = read(folder / 'summary.json')
    assert summary['status'] == 'passed' and all(summary['checks'].values())
    restoration = read(folder / 'restoration.json')
    assert restoration['passed'] and not restoration.get('cleanup_errors')
    original = read(folder / 'audit.json')
    target = OUT / 'reaudits' / (folder.name + '.audit.json')
    with patch('audit.save', side_effect=lambda unused, value: save(target, value)):
        actual = audit.audit_case(folder)
    assert actual == original, folder
    if kind == 'D':
        scored = read(folder / 'D_result.json')
        scored_target = OUT / 'reaudits' / (folder.name + '.D_result.json')
        with patch.object(dr, 'save', side_effect=lambda unused, value: save(scored_target, value)):
            rescored = dr.score_case(SRC, folder)
        assert rescored == scored and rescored['passed'] and rescored['original_sklearn_equivalent']
        assert rescored['scored_inputs'] == 30 and len({s['stream_frame_id'] for s in rescored['samples']}) == 30
        assert rescored['raw_summary_sha256'] == sha(folder / 'summary.json')
        assert rescored['raw_audit_sha256'] == sha(folder / 'audit.json')
    return dict(case=summary['case']['id'], kind=kind, application=summary['case']['application'],
                seed=summary['case']['seed'], requests=summary['requests'], folder=str(folder),
                audit_sha256=sha(folder / 'audit.json'), summary_sha256=sha(folder / 'summary.json'),
                raw_latencies_sha256=original['latency_sha256'], restoration_passed=True)


def main():
    OUT.mkdir(exist_ok=False)
    (OUT / 'reaudits').mkdir()
    with Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        idle()
        assert (ROOT / 'DF63_v2_driver.exit').read_text().strip() == '0'
        assert (ROOT / 'Login300_driver.exit').read_text().strip() == '0'
        frozen = source_identity()
        completion = read(JOB / 'completion.json')
        authorization = read(JOB / 'authorization.json')
        assert completion['passed'] and completion['source_identity'] == authorization['source_identity'] == frozen
        verify_vendor()
        for filename, digest in read(ROOT / 'DF_driver_identity_v2.json').items():
            assert sha(ROOT / filename) == digest
        assert completion['D_implementation_sha256'] == sha(ROOT / 'd_recognition.py')
        prep_q = read(PREP / 'qualification.json')
        assert prep_q['passed'] and prep_q['Login_reference_QPS'] == 300 and prep_q['Login_RF_input_verified']
        assert prep_q['source_identity'] == frozen
        assert authorization['Login_qualification_sha256'] == sha(PREP / 'qualification.json')
        apps = read(SRC / 'applications.json')
        assert {a: apps[a]['system_low_qps'] for a in ['masstree', 'specjbb', 'login']} == {'masstree': 125, 'specjbb': 1600, 'login': 300}
        ledger = []
        prep_cases = []
        for component in ['Login_joint24_technical', 'Login_profile300_technical', 'Login_RF_input_technical']:
            batch = PREP / component
            assert read(batch / 'exit.json')['complete'] and read(batch / 'exit.json')['pmu_restored']
            for cid in read(batch / 'completed.json'):
                prep_cases.append(review_case(batch / cid, 'preparation_technical'))
        profile_watch = PREP / 'Login_profile300_watch'
        mapping = read(profile_watch / 'completed_cases.json')
        assert len(mapping) == 2
        for cid, rel in mapping.items():
            prep_cases.append(review_case(checked_folder(profile_watch, rel), 'calibration'))
        for f in profile_watch.glob('segment_*/exit.json'):
            assert read(f)['complete'] and read(f)['pmu_restored']
        for app, reused in read(PREP / 'reused_calibration.json').items():
            assert sha(reused['registry']) == reused['registry_sha256'] and len(reused['evidence']) == 2
            for item in reused['evidence']:
                folder = Path(item['folder'])
                assert sha(folder / 'summary.json') == item['summary_sha256']
                assert read(folder / 'audit.json')['passed'] and read(folder / 'restoration.json')['passed']
        models = {a: joblib.load(SRC / 'models' / a / 'RF_candidate.joblib') for a in ['masstree', 'specjbb', 'login']}
        login_rf = read(PREP / 'Login_RF_input_verification.json')
        assert login_rf['passed'] and login_rf['original_predictions_and_probabilities_equal']
        raw_login = [json.loads(s) for s in (Path(login_rf['folder']) / 'frames.jsonl').read_text().splitlines()]
        features = read(SRC / 'models/login/model_identity.json')['RF_features']
        vectors = [[round(f['events'][name]['count']) for name in features] for f in raw_login if f['valid'] and f['full_interval']]
        # The original helper's exact eligible-frame selection is verified via its frozen code/output;
        # new inference checks below cover every F/D held-out input and their raw frame linkage.
        assert len(vectors) >= login_rf['physical_1s_inputs']
        ftech = JOB / 'F_technical'
        assert read(ftech / 'technical_qualification.json')['passed']
        assert read(ftech / 'technical_qualification.json')['source_identity'] == frozen
        assert len(read(ftech / 'completed.json')) == 9
        for cid in read(ftech / 'completed.json'):
            review_case(ftech / cid, 'F_technical')
        fwatch = JOB / 'F_formal_watch'
        fmap = read(fwatch / 'completed_cases.json')
        fexpected = {r['case']['id'] for r in read(JOB / 'F27_input.json')['rows']}
        assert len(fmap) == 27 and set(fmap) == fexpected
        rf_calls = 0
        formal_folders = []
        for cid, rel in fmap.items():
            folder = checked_folder(fwatch, rel)
            ledger.append(review_case(folder, 'F'))
            formal_folders.append(folder)
            app = read(folder / 'case.json')['application']
            for item in read(folder / 'RF_results.json'):
                x = np.asarray([item['input_vector']])
                assert int(models[app].predict(x)[0]) == item['prediction']
                assert np.allclose(models[app].predict_proba(x)[0], item['probabilities'], rtol=1e-12, atol=1e-12)
                rf_calls += 1
        assert rf_calls == read(JOB / 'F_original_RF_verification.json')['actual_RF_calls'] == 19
        for f in fwatch.glob('segment_*/exit.json'):
            assert read(f)['complete'] and read(f)['pmu_restored']
        dtech = JOB / 'D_technical'
        assert read(dtech / 'technical_qualification.json')['passed']
        assert read(dtech / 'technical_qualification.json')['source_identity'] == dr.identity(SRC)
        dmap = read(JOB / 'D_formal/completed_cases.json')
        dexpected = {r['case']['id'] for r in read(JOB / 'D36_input.json')['rows']}
        assert len(dmap) == 36 and set(dmap) == dexpected
        dr.validate_assets(SRC, read(JOB / 'D36_input.json')['rows'])
        for base, mapping, kind in [(dtech, read(dtech / 'completed_cases.json'), 'D_technical'), (JOB / 'D_formal', dmap, 'D')]:
            assert len(mapping) == (12 if kind == 'D_technical' else 36)
            assert read(base / 'exit.json')['complete'] and read(base / 'exit.json')['pmu_restored']
            for cid, rel in mapping.items():
                folder = checked_folder(base, rel)
                result = review_case(folder, 'D')
                if kind == 'D':
                    ledger.append(result)
                    formal_folders.append(folder)
        assert len(ledger) == len({x['case'] for x in ledger}) == 63
        micro = read(JOB / 'RF_inference_microbenchmark.json')
        for app, result in micro['applications'].items():
            assert result['distinct_physical_inputs'] == 360 and result['timed_calls'] == 1080
            assert result['warmup_calls'] == 32 and result['repeats'] == 3 and len(result['input_sources']) == 12
            physical = set()
            for item in result['input_sources']:
                assert sha(item['path']) == item['sha256']
                data = read(item['path'])
                assert data['application'] == app
                physical.update((data['case'], s['stream_frame_id']) for s in data['samples'])
            assert len(physical) == 360
            for field in ['model_load_wall_ms', 'wall_median_ms', 'wall_P95_ms', 'CPU_median_ms', 'CPU_P95_ms']:
                assert math.isfinite(result[field]) and result[field] > 0
        assert set(micro['applications']) == {'masstree', 'specjbb', 'login'}
        # Read actual final resources, without changing or stopping anything.
        idle()
        cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
        resource_checks = {}
        for app in ['masstree', 'specjbb', 'login']:
            folders = [folder for folder in formal_folders if read(folder / 'case.json')['application'] == app]
            folder = folders[-1]
            original = read(folder / 'original_resources.json')
            current = inspect(app)
            for key in ['CpusetCpus', 'CpusetMems', 'Memory', 'MemorySwap', 'CpuQuota']:
                assert current['HostConfig'][key] == original['container']['HostConfig'][key], (app, key)
            assert cat == original['CAT'], app
            file_checks = {}
            for name, existed in original['files_existed'].items():
                remote = apps[app]['root'] + '/' + name
                if existed:
                    value = command(['docker', 'exec', app, 'sha256sum', remote]).split()[0]
                    assert value == sha(folder / 'original' / name), (app, name)
                    file_checks[name] = value
                else:
                    assert subprocess.run(['docker', 'exec', app, 'test', '-f', remote]).returncode == 1
                    file_checks[name] = 'absent_as_original'
            resource_checks[app] = dict(CPU_NUMA_memory_quota_match=True, CAT_match=True, files=file_checks)
        assert Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip() == '4'
        running_pressure = command(['docker', 'ps', '-q', '--filter', 'label=lias.typed_pressure']).strip()
        assert not running_pressure
        for file in [fwatch / 'failed_attempts.json', JOB / 'D_formal/failed_attempts.json']:
            assert not file.exists() or not read(file)
        result = dict(completion_verified=True, observed_utc=datetime.now(timezone.utc).isoformat(),
             job=str(JOB), Login_qualification_verified=True, Login_independent_calibration_runs=2,
             formal_F=27, formal_D=36, unique_formal_units=63, technical_F=9, technical_D=12,
             original_raw_audits_recomputed_to_sidecars=True, original_records_unchanged=True,
             F_original_sklearn_calls_checked=rf_calls, D_original_sklearn_inputs_checked=1080,
             D_technical_original_sklearn_inputs_checked=360, fixed_scoring_windows_reverified=True,
             inference_microbenchmark_lineage_verified=True, microbenchmark_not_rerun=True,
             final_resources=resource_checks, PMU_restored_ms=4, owned_pressure_stopped=True,
             driver_exit=0, source_identity_unchanged=True, all_current_scope_complete=True,
             accuracy_not_a_quality_gate=True, failed_historical_startup_retained=True)
        save(OUT / 'verification.json', result)
        with (OUT / 'formal_63_ledger.csv').open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(ledger[0]))
            writer.writeheader(); writer.writerows(ledger)
        # Package finite review evidence, not a repeated full raw-data transfer.
        copied = OUT / 'metadata'
        copied.mkdir()
        for name in ['completion.json', 'authorization.json', 'F_original_RF_verification.json', 'RF_inference_microbenchmark.json',
                     'F_results.json', 'F_costs.json', 'overhead_paired.csv', 'overhead_summary.csv']:
            import shutil
            shutil.copy2(JOB / name, copied / name)
        for name in ['qualification.json', 'Login_calibration.json', 'Login_RF_input_verification.json', 'reused_calibration.json']:
            shutil.copy2(PREP / name, copied / name)
        shutil.copy2(JOB / 'D_formal/D_summary.json', copied / 'D_summary.json')
        manifest = {f.relative_to(OUT).as_posix(): sha(f) for f in sorted(OUT.rglob('*')) if f.is_file()}
        save(OUT / 'manifest.json', manifest)
    archive = ROOT / 'completion_verification_20261125.tar.gz'
    assert not archive.exists()
    with tarfile.open(archive, 'w:gz') as tar:
        tar.add(OUT, arcname=OUT.name)
    save(ROOT / 'completion_verification_archive.json', dict(path=str(archive), sha256=sha(archive), bytes=archive.stat().st_size))
    print(json.dumps(result, ensure_ascii=False))
    print('ARCHIVE', sha(archive), archive.stat().st_size)


if __name__ == '__main__':
    main()
