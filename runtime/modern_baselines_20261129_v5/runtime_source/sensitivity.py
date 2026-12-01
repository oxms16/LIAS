"""Fixed-resource replay only. Does not synthesize closed-loop latency or sampling."""
import argparse
import itertools
import json
from pathlib import Path
from common import read, save
from moving_signals import EIE, MovingReference, average, relative_deviations


def replay(folder, window, alpha, scale, confirmation, tau_factor):
    case, summary = read(folder / 'case.json'), read(folder / 'summary.json')
    if read(folder / 'actions.json') or read(folder / 'RF_results.json'):
        raise ValueError('Sensitivity replay requires fixed-resource data without RF sampling gaps')
    protocol = read(folder / 'effective_protocol.json')
    app = protocol['application']
    iie_features = [p for p in (app['iie_features'] or []) if p in protocol['monitor_events']]
    reference = MovingReference(list(dict.fromkeys(app['eie_features'] + iie_features)), 20)
    signal = EIE(window, alpha, scale, confirmation, absolute=True, ucl_source='smoothed')
    reports = {r['id']: r for r in read(folder / 'reports.json')}
    last, i_streak, new_i, new_e, valid = None, 0, [], [], 0
    tau = protocol['tau0']
    for line in (folder / 'frames.jsonl').read_text().splitlines():
        f = json.loads(line)
        if f['kind'] != 'main' or not f['eligible_roi'] or f['suppress_detector']:
            continue
        good = f['valid'] and reference.valid(f['rates'])
        means = reference.means() if good else None
        adjacent = last is not None and abs(f['begin_seconds'] - last) <= .05
        if not adjacent:
            i_streak = 0
        terms_e = relative_deviations(f['rates'], means, app['eie_features']) if means else {}
        terms_i = relative_deviations(f['rates'], means, iie_features) if means else {}
        obs = signal.update(terms_e, adjacent=adjacent)
        value = average(terms_i, absolute=True)
        if obs['ucl'] is not None:
            valid += 1
        if obs['new_alarm']:
            new_e.append(f['end_seconds'])
        i_streak = i_streak + 1 if obs['ucl'] is not None and value is not None and tau is not None and value > tau * tau_factor else 0
        if i_streak == confirmation:
            new_i.append(f['end_seconds'])
        report = reports.get(f.get('reference_report_id'))
        if good and report and f['begin_seconds'] < report['observed_seconds'] <= f['end_seconds'] and report['p99_ms'] <= app['qos_ms'] and report['completed_since_last_report'] > 0:
            reference.admit(f['rates'])
        last = f['end_seconds'] if good else None
    return {'case': case['id'], 'window': window, 'alpha': alpha, 'L': scale, 'k': confirmation,
            'tau_factor': tau_factor, 'ready_frames': valid, 'new_EIE_alarm_times': new_e, 'new_IIE_alarm_times': new_i,
            'scope': 'Fixed-resource replay; observed latency is unchanged evidence, not recomputed closed-loop performance.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--windows', nargs='+', type=int, default=[20])
    parser.add_argument('--alphas', nargs='+', type=float, default=[.3])
    parser.add_argument('--Ls', nargs='+', type=float, default=[3])
    parser.add_argument('--confirmations', nargs='+', type=int, default=[3])
    parser.add_argument('--tau-factors', nargs='+', type=float, default=[1])
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    save(args.out, [replay(args.folder, *p) for p in itertools.product(args.windows, args.alphas, args.Ls, args.confirmations, args.tau_factors)])
