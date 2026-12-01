"""Independent fixed-resource profiles. Evaluation records cannot calibrate tau."""
import argparse
import json
import math
from collections import defaultdict
import numpy as np
from common import read, save, sha, feature_identity
from design import SEEDS


def calibration(paths):
    grouped = defaultdict(list)
    evidence = []
    seen_folders, seen_cases, contexts = set(), set(), {}
    for folder in paths:
        if folder.resolve() in seen_folders:
            raise ValueError('Duplicate calibration folder is not an independent repeat')
        seen_folders.add(folder.resolve())
        summary = read(folder / 'summary.json')
        if not read(folder / 'audit.json')['passed']:
            raise ValueError('Profile must pass independent raw/formula/restoration audit')
        case = summary['case']
        if case['stage'] not in ('profile', 'baseline') or summary['status'] != 'passed':
            raise ValueError('Only successful, separate profile runs may enter calibration')
        if case['seed'] not in SEEDS[case['stage']]:
            raise ValueError('Calibration accepts only predeclared calibration seeds, not technical/evaluation seeds')
        if case['id'] in seen_cases:
            raise ValueError('Duplicate calibration case is not an independent repeat')
        seen_cases.add(case['id'])
        if read(folder / 'actions.json') or read(folder / 'RF_results.json'):
            raise ValueError('A fixed-resource profile must not invoke actuation/RF')
        spec = read(folder / 'effective_protocol.json')['application']
        context = json.dumps({'stage': case['stage'], 'application': spec,
            'trace': case['qps_trace'], 'levels': case['evaluation_levels']}, sort_keys=True)
        if case['application'] in contexts and contexts[case['application']] != context:
            raise ValueError('Do not mix baseline/profile stages, features, resources, QoS or reference traces for one application')
        contexts[case['application']] = context
        frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
        reports = read(folder / 'reports.json')
        roi = summary['ROI_seconds']
        for level in case['evaluation_levels']:
            begin, end = roi + level['begin'] + 2, roi + level['end'] - 2
            field = 'raw_eie' if case['stage'] == 'baseline' else 'iie'
            values = [f['signals'][field] for f in frames if begin <= f['begin_seconds'] and f['end_seconds'] <= end
                      and f['kind'] == 'main' and f['valid'] and f['full_interval'] and f['eligible_roi']
                      and not f['suppress_detector'] and abs(f['interval_seconds'] - 1) <= .05
                      and f.get('signals', {}).get(field) is not None]
            period = [r['p99_ms'] for r in reports if begin < r['observed_seconds'] <= end and r['completed_since_last_report'] > 0]
            if any(not math.isfinite(v) or v < 0 for v in values + period):
                raise ValueError('Calibration contains nonfinite or negative signal/latency observations')
            fraction = sum(v <= spec['qos_ms'] for v in period) / len(period) if period else 0
            grouped[(case['application'], level['qps'])].append({'seed': case['seed'], 'values': values, 'stage': case['stage'],
                'compliant_fraction': fraction, 'safe': len(values) >= 20 and len(period) >= 20 and fraction >= .95,
                'feature_identity': feature_identity(spec), 'reference_qps': case['qps_trace'][0][1]})
        evidence.append({'folder': str(folder), 'summary_sha256': sha(folder / 'summary.json')})
    result = {}
    for app in sorted({key[0] for key in grouped}):
        acceptable = []
        for (name, qps), rows in grouped.items():
            if name == app and len(rows) == 2 and len({row['seed'] for row in rows}) == 2 and all(row['safe'] for row in rows):
                acceptable.append(qps)
        if not acceptable:
            result[app] = {'qualified': False, 'reason': 'No level passed both independent repeats'}
            continue
        selected = max(acceptable)
        rows = grouped[(app, selected)]
        assert len({row['feature_identity'] for row in rows}) == 1
        assert len({row['reference_qps'] for row in rows}) == 1
        values = [value for row in rows for value in row['values']]
        result[app] = {'qualified': True, 'selected_qps': selected, 'safe_qps': sorted(acceptable),
            'tau': float(np.quantile(values, .95)) if rows[0]['stage'] == 'profile' else None, 'sample_count': len(values),
            'feature_identity': rows[0]['feature_identity'], 'reference_qps': rows[0]['reference_qps'],
            'calibration_rule': 'Each repeat has >=95% valid periodic reports at or below app QoS; pool IIE P95; >=20 valid samples per repeat'}
    return {'profiles': result, 'evidence': evidence, 'evaluation_used': False}


if __name__ == '__main__':
    from pathlib import Path
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+', type=Path)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    save(args.out, calibration(args.folders))
