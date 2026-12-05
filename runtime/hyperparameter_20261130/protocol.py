"""Predeclared, paired Xapian parameter experiments. No hardware imports."""
import hashlib
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parent
SOURCE = EXPERIMENTS / os.environ.get('HYPERPARAMETER_SOURCE', 'moving_ref_rf_bic_20261123')
DEFAULT = dict(window=20, alpha=.3, scale=3, eie_k=3, iie_k=3,
               normal_ms=1000, learning_ms=500, learning_n=10,
               beta=.5, quantile=.95, tau_multiplier=1., pc_count=10)
SEEDS = [7301, 7302, 7303]
CAL_SEEDS = [7201, 7202]
CAL_QPS = [600, 1200, 1800, 2400, 3000]
FORMULA = dict(reference='20 previous complete valid PC samples; compute before admit; exclude action boundaries',
    eie='mean(abs((rate-mu)/mu)), EWMA', iie='mean(abs((rate-mu)/mu)), unsmoothed',
    zero_reference='omit; empty unavailable', ucl='last W smoothed EIE including current; sample SD; no epsilon',
    initial_tau='pooled quantile at highest tested level passing every repetition',
    calibration_qos_ms=10., calibration_max_violation_fraction=.01,
    quantile_method='linear', detection_deadline_s=15., calibration_guard_s=15.,
    minimum_calibration_samples=20, independent_calibration_repetitions=2,
    minimum_detector_coverage=.8, normal_false_alarm_unit='new confirmed episodes per valid hour')

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def variants(family):
    scans = {
        'replay': dict(window=[10, 30], alpha=[.1, .5], scale=[2, 4],
                       eie_k=[2, 4], iie_k=[2, 4], tau_multiplier=[.8, 1.2]),
        'sampling': dict(normal_ms=[500, 2000]),
        'pc': dict(pc_count=[5, 8, 15]),
        'learning': dict(learning_ms=[1000], learning_n=[5, 20]),
        'threshold': dict(beta=[.25, .75], quantile=[.90, .99]),
    }
    if family not in scans:
        raise ValueError(family)
    rows = [dict(id='default', **DEFAULT)]
    for key, values in scans[family].items():
        for value in values:
            rows.append(dict(DEFAULT, **{key: value}, id=f'{key}_{value}'))
    return rows

def profiles(family):
    return ['normal', 'traffic', 'traffic_cpu'] if family in ['sampling', 'pc'] else ['traffic', 'traffic_cpu']

def case(variant, profile, seed, ordinal, *, calibration_qps=None):
    fixed = calibration_qps is not None or profile == 'normal'
    steps = [(60, calibration_qps)] if calibration_qps is not None else (
        [(60, 600)] if profile == 'normal' else [(60, 1800), (120, 3000), (180, 600)])
    end = 180 if calibration_qps is not None else 210
    events = [dict(kind='qps', seconds=t, role='traffic_up' if q > 600 else 'traffic_down', qps=q) for t, q in steps]
    external = 'cpu' if profile == 'traffic_cpu' else 'none'
    if external != 'none':
        events += [dict(kind='pressure', seconds=90, role='external_on', qps=None),
                   dict(kind='pressure_stop', seconds=165, role='external_off', qps=None)]
    events.sort(key=lambda e: e['seconds'])
    last, qps, requests = 0, 600, 0
    for t, q in steps:
        requests += (t-last)*qps
        last, qps = t, q
    requests += (end-last)*qps
    physical = calibration_qps is not None or variant['family'] in ['sampling', 'pc']
    name = f'cal_q{calibration_qps}' if calibration_qps is not None else profile
    return dict(id=f'{variant["id"]}_{name}_s{seed}', application='xapian',
        stage='physics' if physical else 'closedloop', mode='C', observer=physical,
        with_be=False, technical_probe=False, seed=seed, external=external,
        traffic=not fixed, layout='private', cores=3, ways=8, switch_seconds=60,
        high_qps=calibration_qps or (600 if profile == 'normal' else 3000),
        high_seconds=end-60, nominal_roi_seconds=end, expected_requests=requests,
        events=events, diagnostic_rf_times=[], ordinal=ordinal, planned=0,
        variant=variant, profile=profile, calibration_qps=calibration_qps)

def plan(family, ranking=None):
    model = read(SOURCE/'models/xapian/model_identity.json')
    original = model['iie_features']
    ranked = read(ranking) if ranking else original
    if not isinstance(ranked, list) or len(set(ranked)) != len(ranked) or ranked[:10] != original:
        raise ValueError('Ranking must be a unique PC list preserving the frozen first ten, in order')
    rows = []
    for index, v in enumerate(variants(family)):
        v['family'] = family
        v['iie_features'] = ranked[:v['pc_count']]
        v['blocked'] = None if len(ranked) >= v['pc_count'] else 'Missing traceable ranking for enlarged PC set'
        rows.append(v)
    evaluation = []
    # Rotate variant order within seed/profile blocks; all settings retain paired seeds.
    for seed_index, seed in enumerate(SEEDS):
        for profile_index, profile in enumerate(profiles(family)):
            offset = (seed_index+profile_index) % len(rows)
            for v in rows[offset:]+rows[:offset]:
                evaluation.append(case(v, profile, seed, len(evaluation)+1))
    for c in evaluation:
        c['planned'] = len(evaluation)
    return dict(schema=1, family=family, application='xapian', formula=FORMULA,
        default=DEFAULT, variants=rows, evaluation=evaluation, calibration_seeds=CAL_SEEDS,
        calibration_qps=CAL_QPS, ranking_sha256=sha(ranking) if ranking else None,
        source_sha256={p.name: sha(p) for p in sorted(SOURCE.glob('*.py'))},
        model_identity_sha256=sha(SOURCE/'models/xapian/model_identity.json'),
        interpretation='development parameter comparison; retain every result; no superiority assumed',
        physical_runs=len(evaluation) if family != 'replay' else 0,
        be_scope='idle allocation witness; no productive BE throughput claim')

if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--family', choices=['replay','sampling','pc','learning','threshold'], required=True)
    p.add_argument('--ranking', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    with a.out.open('x', encoding='utf-8') as f:
        json.dump(plan(a.family, a.ranking), f, ensure_ascii=False, indent=2)
    print(a.out)
