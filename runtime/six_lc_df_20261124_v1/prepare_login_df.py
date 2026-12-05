"""Authorized Login300 preparation; frozen Lias code and historical RF unchanged."""
import argparse
import copy
import json
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

APPS = ('masstree', 'specjbb', 'login')
LOGIN_LEVELS = [300, 450, 600, 900, 1200]


def profile_rows(spec, make):
    trace = [[0, 300], [120, 450], [180, 600], [240, 900], [300, 1200]]
    rows = []
    for n, seed in enumerate((6401, 6403)):
        case = make('profile', 'login', seed, 'IIE', trace, 360)
        case.update(id='Login300_' + case['id'], ordinal=n + 1, planned=2,
            reference_identity='independent_Login300_reference_v1',
            evaluation_levels=[{'percent': None, 'begin': 60 + 60 * i,
                'end': 120 + 60 * i, 'qps': q} for i, q in enumerate(LOGIN_LEVELS)])
        rows.append({'case': case, 'application': copy.deepcopy(spec), 'tau0': None, 'input_blockers': []})
    return rows


def raw_row(spec, events, make, variant, qps, seconds=75):
    case = make('selection', 'login', 7151, variant, [[0, qps]], seconds)
    case.update(selection_events=list(events), ordinal=1, planned=1,
        selection_role='Login_engineering_qualification_not_feature_training_or_accuracy_evaluation')
    return {'case': case, 'application': copy.deepcopy(spec), 'tau0': None, 'input_blockers': []}


def verify_rf(folder, source, save, read, sha):
    import joblib
    import numpy as np
    from rf_inference import FrozenRF
    meta = read(source / 'models/login/model_identity.json')
    frames = [json.loads(s) for s in (folder / 'frames.jsonl').read_text().splitlines()]
    good = [f for f in frames if f['kind'] == 'main' and f['valid'] and f['eligible_roi']
            and f['full_interval'] and abs(f['interval_seconds'] - 1) <= .05]
    if len(good) < 30:
        raise ValueError('RF interface needs >=30 complete physical one-second inputs')
    x = np.asarray([[round(f['events'][p]['count']) for p in meta['RF_features']] for f in good])
    model = joblib.load(source / 'models/login/RF_candidate.joblib')
    predicted, probabilities, _ = FrozenRF(source / 'models/login/rf_arrays.npz').infer(x)
    assert np.array_equal(predicted, model.predict(x))
    assert np.allclose(probabilities, model.predict_proba(x), atol=1e-12, rtol=1e-12)
    return {'passed': True, 'physical_1s_inputs': len(x), 'original_predictions_and_probabilities_equal': True,
        'model_sha256': meta['model_sha256'], 'folder': str(folder),
        'audit_sha256': sha(folder / 'audit.json'), 'QPS': 2000,
        'scope': 'Real input/inference compatibility only; no pressure accuracy claim'}


def run(source, root):
    sys.path.insert(0, str(source))
    from common import read, save, sha, verify_vendor, feature_identity
    from design import make
    from run import source_identity
    from supervise import supervise, wait_for_runner
    from calibrate import calibration
    from policy import A_FEATURES
    root.mkdir(parents=True, exist_ok=False)
    completed = []

    def state(phase, status='running', **extra):
        save(root / 'status.json', {'phase': phase, 'state': status, 'completed_stages': completed,
            'inspection_seconds': 3600, 'observed_utc': datetime.now(timezone.utc).isoformat(), **extra})

    def qualify(label, rows):
        matrix = root / (label + '_input.json'); save(matrix, {'rows': rows})
        out = root / (label + '_technical'); state(label, output=str(out))
        with (root / (label + '.log')).open('w') as stream:
            child = subprocess.Popen([sys.executable, str(source / 'run.py'), 'run', '--resolved-input',
                str(matrix), '--phase', 'technical', '--out', str(out)], cwd=source,
                stdout=stream, stderr=subprocess.STDOUT)
            try:
                code = wait_for_runner(child, lambda: state(label, pid=child.pid, output=str(out)), 3600)
            except BaseException:
                if child.poll() is None:
                    import signal
                    child.send_signal(signal.SIGINT); child.wait()
                raise
        if code or not read(out / 'technical_qualification.json')['passed']:
            raise RuntimeError(label + ' technical failed; preserve evidence, no blind retry')
        completed.append(label)
        return out / 'technical_qualification.json'

    try:
        verify_vendor()
        apps = read(source / 'applications.json')
        assert len(apps['login']['iie_features']) == 10 and apps['login']['initial_tau'] is None
        original = source_identity()
        save(root / 'authorization.json', {'user_instruction': 'Start the work.',
            'scope': 'Login300 validation, then additional Masstree/Specjbb/Login F27 and D36 after technical gates',
            'old_successes_not_repeated': True, 'inspection_seconds': 3600,
            'Login_reference_QPS': 300, 'Login_profile_levels': LOGIN_LEVELS,
            'feature_selection_reused': apps['login']['iie_selection_path'],
            'formula_PC_RF_QoS_unchanged': True, 'initial_source_identity': original})
        events = list(dict.fromkeys(apps['login']['eie_features'] + apps['login']['iie_features'] + A_FEATURES))
        row = raw_row(apps['login'], events, make, 'joint24_at300_qualification', 300)
        q = qualify('Login_joint24', [row])
        save(root / 'Login_joint_collection_qualification.json', {'passed': True, 'qualification': str(q),
            'QPS': 300, 'monitor_events': read(q.parent / read(q)['runs'][0] / 'effective_protocol.json')['monitor_events']})
        rows = profile_rows(apps['login'], make)
        q = qualify('Login_profile300', rows)
        state('Login_independent_profiles300')
        watch = root / 'Login_profile300_watch'
        if supervise(rows, watch, q, max_retries=2, poll_seconds=3600):
            raise RuntimeError('Independent Login300 profile needs attention; original records retained')
        folders = [watch / p for p in read(watch / 'completed_cases.json').values()]
        registry = calibration(folders); save(root / 'Login_calibration.json', registry)
        login = registry['profiles']['login']
        if not login.get('qualified') or 300 not in login.get('safe_qps', []):
            raise ValueError('No independently qualified Login300 reference; do not lower gates')
        completed.append('Login_independent_profiles300')
        row = raw_row(apps['login'], read(source / 'models/login/model_identity.json')['RF_features'],
                      make, 'RF_input_at2000_qualification', 2000)
        q = qualify('Login_RF_input', [row])
        folder = q.parent / read(q)['runs'][0]
        verification = verify_rf(folder, source, save, read, sha)
        save(root / 'Login_RF_input_verification.json', verification)
        reused = {}
        R = Path('/home/zhaoanbang/lias_revision')
        locations = {'masstree': R / 'paper_remaining_20261124_v12/runs/gap18_low_reference_20261124/calibration_registry.json',
            'specjbb': R / 'paper_remaining_20261124_v8/runs/continued_profiles_20261124/calibration_registry.json'}
        for app, path in locations.items():
            data = read(path); p = data['profiles'][app]
            assert p['qualified'] and p['feature_identity'] == feature_identity(apps[app])
            evidence = []
            for item in data['evidence']:
                f = Path(item['folder']); summary = read(f / 'summary.json')
                if summary['case']['application'] != app: continue
                assert sha(f / 'summary.json') == item['summary_sha256']
                assert summary['status'] == 'passed' and read(f / 'audit.json')['passed']
                assert read(f / 'restoration.json')['passed']
                evidence.append(item)
            assert len(evidence) == 2
            reused[app] = {'profile': p, 'registry': str(path), 'registry_sha256': sha(path), 'evidence': evidence}
        for app, p in [('login', login)] + [(a, d['profile']) for a, d in reused.items()]:
            apps[app].update(initial_tau=p['tau'], system_low_qps=p['reference_qps'])
        # Only input configuration changes; this identity is frozen before any F technical/formal run.
        assert source_identity() == original
        save(source / 'applications.json', apps)
        save(root / 'reused_calibration.json', reused)
        save(root / 'qualification.json', {'passed': True, 'Login_reference_QPS': 300,
            'Login_tau': login['tau'], 'Login_RF_input_verified': True,
            'F_reference_QPS': {a: apps[a]['system_low_qps'] for a in APPS},
            'source_identity': source_identity(), 'formal_D_F_started': False})
        state('Login_preparation_complete', 'complete', qualification=str(root / 'qualification.json'))
        return 0
    except BaseException as exc:
        last = read(root / 'status.json')['phase'] if (root / 'status.json').exists() else 'startup'
        state(last, 'needs_attention', failure=repr(exc), traceback=traceback.format_exc())
        print(traceback.format_exc(), flush=True)
        return 2


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True); p.add_argument('--out', type=Path, required=True)
    a = p.parse_args(); raise SystemExit(run(a.source.resolve(), a.out.resolve()))
