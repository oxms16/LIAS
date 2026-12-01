"""Predeclare the remaining B/C/E2/F matrix. Completed B/I/C is never scheduled."""
import argparse
from collections import Counter
from common import HERE, read, save

SEEDS = {'B': [6301, 6303, 6305], 'C': [6501, 6503, 6505],
         'E': [6701, 6703, 6705], 'F': [6601, 6603, 6605], 'profile': [6401, 6403], 'baseline': [6451, 6453]}
MAIN = ['xapian', 'moses', 'img-dnn']


def expected_requests(trace, end):
    assert trace[0][0] == 0 and all(q > 0 for _, q in trace)
    assert all(a[0] < b[0] and a[1] <= b[1] for a, b in zip(trace, trace[1:])), 'No QPS downshift in the new matrix'
    return int(sum(q * ((trace[n + 1][0] if n + 1 < len(trace) else end) - t)
                   for n, (t, q) in enumerate(trace)))


def make(stage, app, seed, variant, trace, end, be=None):
    case = {'id': f'{stage}_{app}_{be or "none"}_{variant}_s{seed}', 'stage': stage,
            'application': app, 'seed': seed, 'variant': variant, 'BE': be,
            'qps_trace': trace, 'end_seconds': end, 'warmup_seconds': 15,
            'deadline_seconds': max(end + 300, 600), 'be_deadline_seconds': 600,
            'expected_requests': expected_requests(trace, end), 'events': []}
    case['events'] += [{'kind': 'qps', 'seconds': t, 'qps': q} for t, q in trace[1:]]
    if be:
        case['events'].append({'kind': 'BE_start', 'seconds': 60})
        if stage == 'B':
            case['events'].append({'kind': 'BE_stop', 'seconds': 90})
    case['events'].sort(key=lambda event: event['seconds'])
    return case


def cases(stages=('B', 'C', 'E', 'F'), applications=None):
    apps = read(HERE / 'applications.json')
    wanted = set(applications or apps)
    unknown = wanted - apps.keys()
    if unknown:
        raise ValueError('Unknown applications: ' + str(unknown))
    answer = []
    for stage in stages:
        for name, app in apps.items():
            if name not in wanted or stage in ('E', 'F') and name not in MAIN:
                continue
            for index, seed in enumerate(SEEDS[stage]):
                if stage == 'B':
                    for be in ['SC', 'FA', 'FM']:
                        case = make(stage, name, seed, 'EIE', [[0, app['original_eie_qps']]], 120, be)
                        case['baseline_resolution'] = 'independent_qualified_rate_not_above_original'
                        answer.append(case)
                elif stage in ('C', 'profile', 'baseline'):
                    percentages = [20, 60, 100] if stage == 'C' else [20, 40, 60, 80, 100]
                    # First 60 s establish reference/UCL; then independent 60 s levels.
                    trace = [[0, app['max_qps'] // 5]]
                    for n, percent in enumerate(percentages):
                        at, qps = 60 + n * 60, app['max_qps'] * percent // 100
                        if qps != trace[-1][1]:
                            trace.append([at, qps])
                    case = make(stage, name, seed, 'EIE' if stage == 'baseline' else 'IIE', trace, 60 + len(percentages) * 60)
                    case['evaluation_levels'] = [{'percent': p, 'begin': 60 + n * 60,
                        'end': 120 + n * 60, 'qps': app['max_qps'] * p // 100} for n, p in enumerate(percentages)]
                    answer.append(case)
                elif stage == 'E':
                    order = ['EIE+A', 'joint'] if index % 2 == 0 else ['joint', 'EIE+A']
                    for be in ['SC', 'FA', 'FM']:
                        for variant in order:
                            answer.append(make(stage, name, seed, variant,
                                [[0, app['system_low_qps']], [90, app['system_high_qps']]], 240, be))
                elif stage == 'F':
                    order = ['off', 'EIE+A+RF', 'full']
                    order = order[index:] + order[:index]
                    for variant in order:
                        answer.append(make(stage, name, seed, variant, [[0, app['system_low_qps']]], 120))
                else:
                    raise ValueError(stage)
    for n, case in enumerate(answer):
        case.update(ordinal=n + 1, planned=len(answer))
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stages', nargs='+', choices=list(SEEDS), default=['B', 'C', 'E', 'F'])
    parser.add_argument('--apps', nargs='+')
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    rows = cases(args.stages, args.apps)
    save(args.out, {'version': 'remaining-paper-20261123-v1', 'cases': rows,
                    'counts': dict(Counter(c['stage'] for c in rows)), 'hardware_started': False})
    print(dict(runs=len(rows), stages=dict(Counter(c['stage'] for c in rows))))


if __name__ == '__main__':
    main()
