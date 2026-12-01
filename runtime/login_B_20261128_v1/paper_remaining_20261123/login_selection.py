"""Login IIE PCs: original MI/RF intersection and correlation-cluster pipeline.

Requires independent selection runs. Numeric settings absent from the original
paper are explicit operational defaults, not claimed recovered historical values.
"""
import argparse
import json
from pathlib import Path
import numpy as np
from common import HERE, read, save, sha, feature_identity
from design import make

DEFAULTS = {'window_frames': 5, 'stride_frames': 1, 'percentiles': [25, 50, 75],
            'MI_top': 30, 'RF_top': 30, 'clusters': 10, 'RF_trees': 100,
            'random_state': 42, 'linkage': 'average',
            'window_QoS_label': 'any_valid_period_P99_above_application_QoS'}
SELECTION_SEEDS = (6801, 6803)


def event_list(path):
    names = [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if len(set(names)) != len(names) or len(names) < 10:
        raise ValueError('Declare at least ten distinct candidate PCs; do not substitute an existing EIE set')
    return names


def collector_plan(events):
    spec = read(HERE / 'applications.json')['login']
    rows = []
    for seed in SELECTION_SEEDS:
        trace = [[0, spec['max_qps'] // 5]] + [[60*n, spec['max_qps'] * n // 5] for n in range(2, 6)]
        case = make('selection', 'login', seed, 'IIE_PC_training', trace, 360)
        case['selection_events'] = events
        case['selection_role'] = 'independent_PC_training_not_tau_or_evaluation'
        rows.append({'case': case, 'application': spec, 'tau0': None, 'input_blockers': []})
    for n, row in enumerate(rows):
        row['case'].update(ordinal=n + 1, planned=len(rows))
    return {'rows': rows, 'runs': 2, 'role': 'independent_Login_PC_selection',
            'candidate_PC_count': len(events), 'hardware_started': False,
            'quality': 'All declared PCs need >=10% runtime and >=90% valid physical coverage. No synthetic merge across disjoint runs.'}


def training_arrays(folders, events, config):
    raw_x, raw_latency, windows, labels, sources = [], [], [], [], []
    seen_folders, seen_cases, seen_seeds, context = set(), set(), set(), None
    for folder in folders:
        if folder.resolve() in seen_folders:
            raise ValueError('Duplicate selection folder is not an independent training repeat')
        seen_folders.add(folder.resolve())
        summary, audit = read(folder / 'summary.json'), read(folder / 'audit.json')
        case = summary['case']
        if case['stage'] != 'selection' or case['application'] != 'login' or summary['status'] != 'passed' or not audit['passed']:
            raise ValueError('Only independently audited Login selection runs are accepted')
        if case['seed'] not in SELECTION_SEEDS:
            raise ValueError('Only predeclared Login training seeds 6801/6803 are accepted, never technical/evaluation seeds')
        if case['id'] in seen_cases or case['seed'] in seen_seeds:
            raise ValueError('Duplicate Login case/seed is not an independent training repeat')
        seen_cases.add(case['id'])
        seen_seeds.add(case['seed'])
        if read(folder / 'actions.json') or read(folder / 'RF_results.json'):
            raise ValueError('Selection must use fixed resources and no RF')
        if case['selection_events'] != events:
            raise ValueError('All PCs must be simultaneously measured; refuse synthetic joins of disjoint feature runs')
        reports = {row['id']: row for row in read(folder / 'reports.json')}
        driver = read(folder / 'driver_events.json')
        frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
        spec = read(folder / 'effective_protocol.json')['application']
        identity = json.dumps({'features_and_resources': feature_identity(spec), 'application': spec,
                               'trace': case['qps_trace']}, sort_keys=True)
        if context is not None and identity != context:
            raise ValueError('Login training repeats must share resources, QoS, features and request trace')
        context = identity
        current = []
        for frame in frames:
            if frame['kind'] != 'main' or not frame['eligible_roi'] or frame['suppress_detector']:
                continue
            r = reports.get(frame.get('reference_report_id'))
            if r and r['published_seconds'] > frame['reference_read_seconds']:
                raise ValueError('Training must not use a latency report published after the collector read')
            valid = (frame['valid'] and frame['full_interval'] and abs(frame['interval_seconds'] - 1) <= .05
                     and r and r['completed_since_last_report'] > 0
                     and frame['begin_seconds'] < r['observed_seconds'] <= frame['end_seconds'])
            if not valid or any(frame['begin_seconds'] < e['observed_seconds'] <= frame['end_seconds'] for e in driver if e['kind'] == 'qps'):
                current = []
                continue
            vector = [frame['rates'][event] for event in events]
            if not np.isfinite(vector).all() or min(vector) < 0 or not np.isfinite(r['p99_ms']) or r['p99_ms'] < 0:
                raise ValueError('Training observations must contain finite, nonnegative PC rates and latency')
            raw_x.append(vector)
            raw_latency.append(r['p99_ms'])
            if current and abs(frame['begin_seconds'] - current[-1][0]) > .05:
                current = []
            # Never construct a statistical window across a request-level change.
            qps = case['qps_trace'][0][1]
            for event in driver:
                if event['kind'] == 'qps' and event['observed_seconds'] <= frame['begin_seconds']:
                    qps = event['qps']
            if current and current[-1][3] != qps:
                current = []
            current.append((frame['end_seconds'], vector, r['p99_ms'], qps))
            if len(current) >= config['window_frames'] and (len(current) - config['window_frames']) % config['stride_frames'] == 0:
                chosen = current[-config['window_frames']:]
                matrix = np.asarray([row[1] for row in chosen])
                statistics = np.stack([matrix.mean(axis=0), matrix.var(axis=0),
                                      *[np.percentile(matrix, p, axis=0) for p in config['percentiles']]], axis=1)
                windows.append(statistics.reshape(-1))
                labels.append(int(max(row[2] for row in chosen) > spec['qos_ms']))
        sources.append({'case': case['id'], 'seed': case['seed'], 'frames_sha256': sha(folder / 'frames.jsonl'),
                        'reports_sha256': sha(folder / 'reports.json'), 'audit_sha256': sha(folder / 'audit.json')})
    if seen_seeds != set(SELECTION_SEEDS):
        raise ValueError('Need both independent predeclared selection seeds 6801/6803')
    if len(windows) < 40 or set(labels) != {0, 1}:
        raise ValueError('Need enough windows and both QoS label classes; do not move the QoS boundary to manufacture them')
    return np.asarray(raw_x), np.asarray(raw_latency), np.asarray(windows), np.asarray(labels), sources


def select(raw, latency, windows, labels, events, config):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.feature_selection import mutual_info_regression
    from sklearn.cluster import AgglomerativeClustering
    if raw.shape[1] != len(events) or not np.isfinite(raw).all() or not np.isfinite(windows).all():
        raise ValueError('Missing/nonfinite PC observations are not zero-imputed')
    stats = 2 + len(config['percentiles'])
    assert windows.shape[1] == len(events) * stats
    mi = mutual_info_regression(raw, latency, random_state=config['random_state'])
    forest = RandomForestClassifier(n_estimators=config['RF_trees'], random_state=config['random_state'], n_jobs=1)
    forest.fit(windows, labels)
    importance = forest.feature_importances_.reshape(len(events), stats).sum(axis=1)
    usable = [i for i in range(len(events)) if np.std(raw[:, i]) > 0]
    mi_order = sorted(usable, key=lambda i: (-mi[i], events[i]))
    rf_order = sorted(usable, key=lambda i: (-importance[i], events[i]))
    candidate = sorted(set(mi_order[:config['MI_top']]) & set(rf_order[:config['RF_top']]))
    if len(candidate) < config['clusters']:
        raise ValueError('MI/RF intersection smaller than cluster count; retain failure, do not expand cutoffs after seeing results')
    correlation = np.corrcoef(raw[:, candidate], rowvar=False)
    distance = np.clip(1 - np.abs(correlation), 0, 1)
    distance = (distance + distance.T) / 2
    np.fill_diagonal(distance, 0)
    try:
        clusterer = AgglomerativeClustering(n_clusters=config['clusters'], metric='precomputed', linkage=config['linkage'])
    except TypeError:
        clusterer = AgglomerativeClustering(n_clusters=config['clusters'], affinity='precomputed', linkage=config['linkage'])
    groups = clusterer.fit_predict(distance)
    selected = [min((candidate[j] for j in range(len(candidate)) if groups[j] == g),
                    key=lambda i: (-importance[i], events[i])) for g in range(config['clusters'])]
    selected.sort(key=lambda i: (-importance[i], events[i]))
    return {'iie_features': [events[i] for i in selected],
            'MI_rank': [{'event': events[i], 'score': float(mi[i])} for i in mi_order],
            'RF_rank': [{'event': events[i], 'score': float(importance[i])} for i in rf_order],
            'intersection': [events[i] for i in candidate],
            'cluster_membership': {events[i]: int(groups[j]) for j, i in enumerate(candidate)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'select'])
    parser.add_argument('--events', type=Path, required=True)
    parser.add_argument('--runs', nargs='+', type=Path)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--freeze', action='store_true', help='Publish only Login features; requires independently qualified selection result')
    args = parser.parse_args()
    events = event_list(args.events)
    if args.action == 'plan':
        save(args.out, collector_plan(events))
        return
    if args.out.exists():
        raise FileExistsError('Selection output already exists; preserve it and use a new output path')
    if args.freeze and read(HERE / 'applications.json')['login']['iie_features']:
        raise ValueError('Login already has a frozen selection; never silently overwrite it')
    config = read(args.config) if args.config else DEFAULTS
    raw, latency, windows, labels, sources = training_arrays(args.runs, events, config)
    chosen = select(raw, latency, windows, labels, events, config)
    result = {**chosen, 'config': config, 'training_sources': sources, 'training_windows': len(labels),
              'role': 'Login_original_two_phase_IIE_selection', 'evaluation_used': False,
              'numeric_settings_status': 'Explicit_operational_defaults_not_claimed_recovered_original_values'}
    save(args.out, result)
    if args.freeze:
        apps = read(HERE / 'applications.json')
        if apps['login']['iie_features']:
            raise ValueError('Login already has a frozen selection; never silently overwrite it')
        apps['login'].update(iie_features=chosen['iie_features'], iie_feature_status='FROZEN_BY_ORIGINAL_PIPELINE',
                             iie_selection_sha256=sha(args.out), iie_selection_path=str(args.out))
        save(HERE / 'applications.json', apps)
    print(json.dumps({'selected_PCs': len(chosen['iie_features']), 'evaluation_used': False, 'frozen': args.freeze}))


if __name__ == '__main__':
    main()
