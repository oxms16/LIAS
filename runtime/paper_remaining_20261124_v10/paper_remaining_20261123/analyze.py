"""Run-level detection/LC/BE/cost tables; plots are explicit opt-in."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median
import numpy as np
from common import read, save


def correlation(pairs):
    if len(pairs) < 3:
        return None
    x, y = np.asarray(pairs).T
    if np.std(x) == 0 or np.std(y) == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def one(folder):
    result, audit = read(folder / 'summary.json'), read(folder / 'audit.json')
    assert result['status'] == 'passed' and audit['passed']
    case = result['case']
    spec = read(folder / 'effective_protocol.json')['application']
    rows = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
    reports = read(folder / 'reports.json')
    events = read(folder / 'driver_events.json')
    valid = [f for f in rows if f.get('signals', {}).get('ucl_ready')]
    period_all = [r for r in reports if result['ROI_seconds'] <= r['observed_seconds'] <= result['LC_exit_seconds']]
    periods = [r for r in period_all if r['completed_since_last_report'] > 0]
    pairs_e, pairs_i, pairs_cpi = [], [], []
    for f in valid:
        samples = [r for r in reports if f['begin_seconds'] < r['observed_seconds'] <= f['end_seconds']]
        if not samples:
            continue
        latency = samples[-1]['p99_ms']
        s = f['signals']
        if s['eie'] is not None:
            pairs_e.append((s['eie'], latency))
        if s['iie'] is not None:
            pairs_i.append((s['iie'], latency))
        rates = f['rates']
        if rates and rates.get('instructions', 0) > 0:
            pairs_cpi.append((rates['cpu-cycles'] / rates['instructions'], latency))
    answer = {'case': case['id'], 'stage': case['stage'], 'application': case['application'], 'BE': case['BE'],
              'variant': case['variant'], 'seed': case['seed'], 'requests': result['requests'],
              'period_reports_used': len(periods), 'period_reports_without_completions': len(period_all) - len(periods),
              'P99_ms': result['pooled_p99_ms'],
              'period_P99_above_QoS_fraction': sum(r['p99_ms'] > spec['qos_ms'] for r in periods) / len(periods) if periods else None,
              'EIE_latency_Pearson': correlation(pairs_e), 'IIE_latency_Pearson': correlation(pairs_i),
              'CPI_latency_Pearson': correlation(pairs_cpi), 'RF_calls': result['RF_calls'], 'actions': len(result['actions'])}
    targets = [e for e in events if e['kind'] in ('BE_start', 'qps')]
    windows = []
    for event in targets:
        begin = event['observed_seconds']
        chosen = [f for f in valid if f['begin_seconds'] >= begin and f['end_seconds'] <= begin + 15]
        eligible_seconds = sum(f['interval_seconds'] for f in chosen)
        prior = [f for f in valid if f['end_seconds'] <= begin]
        key = 'eie_new_alarm' if case['stage'] == 'B' else None
        onsets = [f for f in chosen if f['signals'].get(key)] if key else [f for f in chosen if f.get('iie_policy', {}).get('streak') == 3]
        carry = bool(prior and (prior[-1]['signals'].get('eie_alarm') if key else prior[-1].get('iie_policy', {}).get('alarm')))
        windows.append({'event': event, 'eligible_seconds_15s': eligible_seconds, 'window_eligible': eligible_seconds >= 12,
                        'alarm_already_active': carry, 'new_onset': bool(onsets),
                        'confirmation_delay_seconds': onsets[0]['observed_seconds'] - begin if onsets else None})
    answer['event_windows'] = windows
    first_event = targets[0]['observed_seconds'] if targets else float('inf')
    answer['baseline_new_EIE_alarms'] = sum(bool(f['signals'].get('eie_new_alarm')) for f in valid if f['end_seconds'] < first_event)
    work = audit['native_work']
    if work and 'throughput' in work:
        answer.update(BE_throughput=work['throughput'], BE_unit=work['unit'], BE_wall_seconds=work['wall_seconds'],
                      BE_LC_overlap_seconds=work['LC_overlap_seconds'])
    start, end = result['ROI_seconds'], result['LC_exit_seconds']
    cores, ways = spec['cores'], spec['ways']
    last, core_seconds, way_seconds = start, 0., 0.
    for action in result['actions']:
        t = action['verified_seconds']
        core_seconds += cores * (t - last)
        way_seconds += ways * (t - last)
        cores, ways, last = action['to_cores'], action['to_ways'], t
    answer.update(LC_core_seconds=core_seconds + cores * (end - last), LC_way_seconds=way_seconds + ways * (end - last))
    before, after = result['initial_usage'], result['final_usage']
    answer['runner_and_children_CPU_seconds'] = sum(after[k] - before[k] for k in before if k.endswith('_seconds'))
    answer['runner_peak_RSS_bytes'] = after['runner_peak_rss_bytes']
    answer['algorithm_CPU_seconds'] = result['algorithm_CPU_seconds']
    answer['RF_inference_CPU_seconds'] = result['RF_inference_CPU_seconds']
    return answer


def summarize(rows):
    grouped, by_seed = defaultdict(list), {}
    for row in rows:
        key = tuple(row.get(k) for k in ('stage', 'application', 'BE', 'variant'))
        grouped[key].append(row)
        seed_key = (*key, row['seed'])
        assert seed_key not in by_seed, 'Duplicate experimental cell/seed'
        by_seed[seed_key] = row
    groups = []
    for key, values in grouped.items():
        record = dict(zip(('stage', 'application', 'BE', 'variant'), key))
        record['runs'] = len(values)
        for metric in ['P99_ms', 'period_P99_above_QoS_fraction', 'BE_throughput', 'LC_core_seconds', 'LC_way_seconds',
                       'runner_and_children_CPU_seconds', 'runner_peak_RSS_bytes']:
            available = [v[metric] for v in values if v.get(metric) is not None]
            record['median_' + metric] = median(available) if available else None
        groups.append(record)
    pairs = []
    for row in rows:
        baseline = 'EIE+A' if row['stage'] == 'E' else 'off' if row['stage'] == 'F' else None
        if baseline is None or row['variant'] == baseline:
            continue
        match = by_seed.get((row['stage'], row['application'], row['BE'], baseline, row['seed']))
        if match is None:
            raise ValueError('Missing same-seed baseline for ' + row['case'])
        pair = {'case': row['case'], 'baseline': match['case'], 'P99_change_percent': 100 * (row['P99_ms'] / match['P99_ms'] - 1),
                'P99_difference_ms': row['P99_ms'] - match['P99_ms']}
        if 'BE_throughput' in row:
            assert row['BE_unit'] == match['BE_unit']
            pair['BE_throughput_ratio'] = row['BE_throughput'] / match['BE_throughput']
        pairs.append(pair)
    return {'runs': rows, 'groups': groups, 'same_seed_pairs': pairs,
            'statistics_scope': 'Run-level medians and paired descriptive comparisons; temporal frames are not independent repeats.'}


def plot(folder, out):
    import matplotlib.pyplot as plt
    reports = read(folder / 'reports.json')
    frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
    frames = [f for f in frames if f.get('signals', {}).get('eie') is not None]
    fig, axes = plt.subplots(4, 1, figsize=(8, 7), sharex=True)
    t = [f['end_seconds'] for f in frames]
    axes[0].plot(t, [f['signals']['eie'] for f in frames], label='EIE')
    axes[0].plot(t, [f['signals']['ucl'] for f in frames], label='UCL')
    axes[1].plot(t, [f['signals']['iie'] for f in frames], label='IIE')
    policies = [(f['end_seconds'], f.get('joint', {}).get('policy', f.get('iie_policy', {}))) for f in frames]
    axes[1].plot([x for x, p in policies if p.get('threshold') is not None], [p['threshold'] for x, p in policies if p.get('threshold') is not None], label='tau')
    axes[2].plot([r['observed_seconds'] for r in reports], [r['p99_ms'] for r in reports], label='LC P99 (ms)')
    valid = [f for f in frames if f['rates'] and f['rates'].get('instructions', 0) > 0]
    axes[3].plot([f['end_seconds'] for f in valid], [f['rates']['cpu-cycles'] / f['rates']['instructions'] for f in valid], label='CPI')
    for ax in axes:
        ax.legend()
        ax.grid(alpha=.2)
    axes[-1].set_xlabel('Monotonic seconds since trial start')
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--figures', action='store_true')
    args = parser.parse_args()
    supervised = args.data / 'completed_cases.json'
    folders = [args.data / p for p in read(supervised).values()] if supervised.exists() else [p.parent for p in sorted(args.data.glob('*/audit.json'))]
    if not folders:
        parser.error('No independently audited runs')
    result = summarize([one(p) for p in folders])
    result['retained_engineering_failed_attempts'] = read(args.data / 'failed_attempts.json') if (args.data / 'failed_attempts.json').exists() else []
    save(args.out, result)
    if args.figures:
        for folder in folders:
            plot(folder, folder / 'signals.pdf')
