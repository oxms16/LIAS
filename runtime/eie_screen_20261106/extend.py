"""Small declared ratio families and full per-feature diagnostics,offline only."""
import argparse
import json
from pathlib import Path

import numpy as np

from screen import HERE, Candidate, aggregate, event_metrics, load_data, read, replay, save, sha, table


def main(out):
    plan = read(HERE/'plan.json')
    extension = read(HERE/'extension_plan.json')
    data, hashes, native_checks = load_data(plan)
    features = list(dict.fromkeys(data[0]['protocol']['eie_features']+data[0]['protocol']['iie_features']
                                  +['cpu-cycles', 'instructions']))
    families = {name: (names, 'cpu-cycles' if name.endswith('_cycle') else 'instructions')
                for name, names in extension['small_semantic_families'].items()}
    single = {f'{k}_per_{denom}': ([k], denom) for k in features for denom in ['instructions', 'cpu-cycles'] if k != denom}
    metrics, transforms = [], []
    for name, (names, denom) in {**families, **single}.items():
        for case in data:
            if case['prefix_only']:
                continue
            rows = replay(case, names, denom)
            metrics.extend(event_metrics(case, name, rows, horizon) for horizon in [15, 30])
            at = max(x for x in [case['qps_event'], case['external_event']] if x is not None)
            phase = [r for r in rows if r['begin'] >= at+2 and r['end'] <= at+30
                     and r['detector']['state'] == 'observed']
            transforms.append({'cohort': case['cohort'], 'case': case['case'], 'group': case['group'],
                'high_qps': case['high_qps'], 'cores': case['cores'], 'seed': case['seed'],
                'candidate': name, 'phase_frames': len(phase),
                'mean_abs_deviation': float(np.mean([r['detector']['raw'] for r in phase])) if phase else None,
                'median_abs_deviation': float(np.median([r['detector']['raw'] for r in phase])) if phase else None})
    # Native old thresholds remain a separate detector,not mixed into core-rule rankings.
    for case in data:
        if case['cohort'] != 'old_source24':
            continue
        rows = []
        for row in case['frames']:
            s = row['original']['signals']
            d = s['eie']['absolute'] if s['state'] == 'observed' else {'state': s['state'], 'ready': False}
            rows.append({**row, 'detector': d})
        metrics.extend(event_metrics(case, 'old_native_absolute', rows, horizon) for horizon in [15, 30])
    iie = []
    for case in data:
        if case['cohort'] != 'fixed_resource12' or case['cores'] != 4:
            continue
        s = case['summary']
        phase = [f for f in case['frames'] if f['begin'] >= case['qps_event']+2
                 and f['end'] <= case['qps_event']+30 and f['original']['signals']['state'] == 'observed']
        values = [f['original']['signals']['iie'] for f in phase]
        iie.append({'case': case['case'], 'high_qps': case['high_qps'], 'seed': case['seed'],
            'IIE_min': min(values), 'IIE_median': float(np.median(values)), 'IIE_max': max(values),
            'frames': len(values), 'high_reports': s['high_report_count'],
            'high_report_violation10': s['high_violation_ratio_10ms'],
            'scope': 'Each run has its own low600QPS4core baseline;not a calibrated transferable tau or an extra strategy'})
    out.mkdir(parents=True, exist_ok=False)
    table(out/'per_run_events.csv', metrics)
    table(out/'event_groups.csv', aggregate(metrics))
    table(out/'transformed_feature_responses.csv', transforms)
    table(out/'existing4core_IIE.csv', iie)
    save(out/'extension_summary.json', {'passed': True, 'extension_plan_sha256': sha(HERE/'extension_plan.json'),
        'script_sha256': sha(Path(__file__)), 'core_screen_sha256': sha(HERE/'screen.py'),
        'input_sha256': hashes, 'families': {k: {'features': v[0], 'denominator': v[1]} for k, v in families.items()},
        'all_single_feature_diagnostic_count': len(single),
        'groups': aggregate([r for r in metrics if r['candidate'] in families or r['candidate'] == 'old_native_absolute']),
        'existing4core_IIE': iie, 'hardware_workload_launched': False,
        'scope': extension['role'], 'native_formula_frames_reconciled': sum(x['formula_frames'] for x in native_checks)})
    print(json.dumps({'passed': True, 'families': len(families), 'single_diagnostics': len(single), 'out': str(out)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args().out)
