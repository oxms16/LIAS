"""Recompute PC-count / actual-interval archives with the frozen moving formulas.

Uses original physical intervals, never synthesizes 2 s by dropping 1 s frames.
Each PC-count / interval combination needs independent calibration for IIE alarms.
"""
import argparse
import json
from pathlib import Path
from statistics import median
import numpy as np
from common import read, save, sha
from moving_signals import EIE, MovingReference, admit_stable, average, relative_deviations


def load(folder):
    summary = read(folder / 'summary.json')
    if summary['status'] != 'passed' or summary.get('actions'):
        raise ValueError('Only completed fixed-resource records are accepted')
    for name in ('actions.json', 'RF_results.json'):
        if (folder / name).exists() and read(folder / name):
            raise ValueError('Actions/RF gaps are not PC-count fixed-resource evidence')
    if summary.get('RF_calls', 0):
        raise ValueError('RF sampling gaps must be separately evaluated')
    parameters = read(folder / 'effective_protocol.json')
    app = parameters.get('application')
    features = app if isinstance(app, dict) else parameters
    frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
    reports = read(folder / 'reports.json')
    intervals = [f['interval_seconds'] for f in frames if f['kind'] == 'main' and f['valid'] and f.get('full_interval', True)]
    if not intervals:
        raise ValueError('No valid physical intervals')
    physical_ms = 1000 if .8 <= median(intervals) <= 1.5 else 2000 if 1.6 <= median(intervals) <= 3 else None
    if physical_ms is None:
        raise ValueError('Archive has an unsupported/mixed physical interval; do not silently resample')
    return summary, features, frames, reports, physical_ms


def signal_rows(folder, count, qos_ms, required_ms=None):
    summary, features, frames, reports, actual_ms = load(folder)
    if required_ms is not None and actual_ms != required_ms:
        raise ValueError('The actual recorded interval differs from the requested interval')
    iie = features['iie_features'][:count]
    eie = features['eie_features']
    if count <= 0 or len(iie) != count:
        raise ValueError('Cannot manufacture missing PCs or change their declared order')
    available = set().union(*(set(f['events']) for f in frames if f['kind'] == 'main'))
    if not set(eie + iie) <= available:
        raise ValueError('Required PCs were not physically collected in this archive')
    reference = MovingReference(list(dict.fromkeys(eie + iie)), 20)
    detector = EIE(20, .3, 3, 3, absolute=True, ucl_source='smoothed')
    output, last = [], None
    for frame in frames:
        if frame['kind'] != 'main' or not frame['eligible_roi'] or frame['suppress_detector']:
            continue
        valid = frame['valid'] and reference.valid(frame['rates'])
        means = reference.means() if valid else None
        adjacent = last is not None and abs(frame['begin_seconds'] - last) <= .05
        report_id = frame.get('reference_report_id')
        if 'reference_report_id' in frame:
            report = next((r for r in reports if r['id'] == report_id), None)
        else:
            report = next((r for r in reversed(reports) if r['observed_seconds'] <= frame['end_seconds']), None)
        terms_e = relative_deviations(frame['rates'], means, eie) if means else {}
        terms_i = relative_deviations(frame['rates'], means, iie) if means else {}
        observed = detector.update(terms_e, adjacent=adjacent)
        output.append({'begin_seconds': frame['begin_seconds'], 'end_seconds': frame['end_seconds'],
                       'adjacent': adjacent, 'valid': valid, 'ucl_ready': observed['ucl'] is not None,
                       'iie': average(terms_i, True), 'eie_new_alarm': observed['new_alarm']})
        if valid and admit_stable(frame, report, qos_ms):
            reference.admit(frame['rates'])
        last = frame['end_seconds'] if valid else None
    return output, reports, actual_ms


def tau_from_spec(entries, count, qos, actual_ms):
    levels = {}
    sources = []
    for entry in entries:
        folder = Path(entry['folder'])
        case = read(folder / 'summary.json')['case']
        role = str(case.get('stage', '')) + case.get('id', '')
        if 'calib' not in role and 'profile' not in role:
            raise ValueError('Evaluation data cannot determine the sensitivity threshold')
        rows, reports, _ = signal_rows(folder, count, qos, actual_ms)
        begin, end = entry['begin_seconds'], entry['end_seconds']
        values = [r['iie'] for r in rows if r['iie'] is not None and r['begin_seconds'] >= begin and r['end_seconds'] <= end]
        periods = [r['p99_ms'] for r in reports if begin <= r['observed_seconds'] <= end and r['completed_since_last_report'] > 0]
        passed = len(values) >= 20 and len(periods) >= 20 and sum(v <= qos for v in periods) / len(periods) >= .95
        levels.setdefault(entry['qps'], []).append((entry['seed'], values, passed))
        sources.append({'folder': str(folder), 'frames_sha256': sha(folder / 'frames.jsonl'), 'reports_sha256': sha(folder / 'reports.json')})
    safe = [q for q, runs in levels.items() if len(runs) >= 2 and len({r[0] for r in runs}) == len(runs) and all(r[2] for r in runs)]
    if not safe:
        return None, sources
    selected = max(safe)
    values = [v for _, samples, _ in levels[selected] for v in samples]
    return float(np.quantile(values, .95)), sources


def analyze(folder, counts, qos_ms, calibration_spec=None, interval_ms=None):
    result = []
    for count in counts:
        rows, _, actual = signal_rows(folder, count, qos_ms, interval_ms)
        tau, calibration_sources = tau_from_spec(calibration_spec, count, qos_ms, actual) if calibration_spec else (None, [])
        streak, alarms = 0, []
        for row in rows:
            if not row['adjacent']:
                streak = 0
            streak = streak + 1 if tau is not None and row['ucl_ready'] and row['iie'] is not None and row['iie'] > tau else 0
            if streak == 3:
                alarms.append(row['end_seconds'])
        result.append({'iie_PC_count': count, 'physical_interval_ms': actual, 'qos_ms': qos_ms, 'tau': tau,
            'calibration_status': 'INDEPENDENT_MATCHED_CALIBRATION' if tau is not None else 'NEEDS_MATCHING_CALIBRATION',
            'IIE_new_alarm_seconds': alarms if tau is not None else None,
            'EIE_new_alarm_seconds': [r['end_seconds'] for r in rows if r['eie_new_alarm']],
            'calibration_sources': calibration_sources, 'rows': rows,
            'source_identity': {'frames_sha256': sha(folder / 'frames.jsonl'), 'reports_sha256': sha(folder / 'reports.json')},
            'scope': 'Existing collection projected to declared PCs. Not new reduced-PC PMU coverage, overhead, or closed-loop P99 evidence.'})
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--counts', nargs='+', type=int, default=[5, 8, 10])
    parser.add_argument('--qos-ms', required=True, type=float)
    parser.add_argument('--physical-interval-ms', choices=[1000, 2000], type=int)
    parser.add_argument('--calibration-spec', type=Path, help='JSON list: folder/qps/seed/begin_seconds/end_seconds for independent profiles')
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    save(args.out, analyze(args.folder, args.counts, args.qos_ms,
                          read(args.calibration_spec) if args.calibration_spec else None, args.physical_interval_ms))
