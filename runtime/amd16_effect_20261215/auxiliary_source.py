"""Offline EIE screening on immutable acquired traces. No hardware/control I/O."""
import argparse
import csv
import hashlib
import json
import math
from collections import deque
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent
SOFTWARE = {'cpu-clock', 'task-clock', 'context-switches'}
SMC = 'machine_clears.smc'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode('utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table(path, rows):
    if not rows:
        return
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def close(x, y):
    assert math.isclose(float(x), float(y), rel_tol=1e-11, abs_tol=1e-11), (x, y)


class Candidate:
    def __init__(self, features, denominator=None, native_old=False):
        self.features, self.denominator = list(features), denominator
        self.native_old = native_old
        self.prefix, self.base = [], None
        self.anchor, self.z = None, 0. if native_old else None
        self.window = deque(maxlen=20)
        self.streak, self.previous = 0, False
        self.last_end = None

    def representation(self, rates):
        scale = self.anchor/rates[self.denominator] if self.denominator else 1.
        return {k: rates[k]*scale for k in self.features}

    def update(self, frame):
        rates = frame['rates']
        good = frame['valid'] and all(k in rates and math.isfinite(rates[k]) and rates[k] >= 0
                                     for k in self.features)
        if self.denominator:
            good = good and rates.get(self.denominator, 0) > 0
        if not good:
            self.streak, self.previous, self.last_end = 0, False, None
            return {'state': 'invalid', 'ready': False}
        if self.last_end is not None and frame['begin']-self.last_end > .05:
            self.streak, self.previous = 0, False
        self.last_end = frame['end']
        if self.base is None:
            self.prefix.append(rates)
            if len(self.prefix) < 20:
                return {'state': 'fitting', 'ready': False}
            self.anchor = np.mean([r[self.denominator] for r in self.prefix]) if self.denominator else None
            self.base = {k: float(np.mean([self.representation(r)[k] for r in self.prefix])) for k in self.features}
            return {'state': 'baseline_ready', 'ready': False}
        x = self.representation(rates)
        terms = {k: (x[k]-self.base[k])/max(self.base[k], 1.) for k in self.features}
        raw = float(np.mean([abs(v) for v in terms.values()]))
        self.z = raw if self.z is None else .3*raw+.7*self.z
        self.window.append(self.z if self.native_old else raw)
        sigma = float(np.std(self.window))
        sigma = max(sigma, 1e-6) if self.native_old else sigma+1e-6
        ucl = float(np.mean(self.window))+3*sigma*math.sqrt(.3/1.7)
        ready = len(self.window) == 20
        above = ready and self.z > ucl
        self.streak = self.streak+1 if above else 0
        alarm = self.streak >= 3
        new = alarm and not self.previous
        self.previous = alarm
        return {'state': 'observed', 'ready': ready, 'raw': raw, 'value': self.z,
                'ucl': ucl, 'above': above, 'alarm': alarm, 'new_alarm': new,
                'streak': self.streak, 'terms': terms}


def load_data(plan):
    result, hashes, native_checks = [], {}, []
    paths = dict(plan['primary_cohorts'])
    paths['current_prefix9'] = plan['diagnostic_cohort']
    for cohort, relative in paths.items():
        root = PROJECT/relative
        protocol = read(root/'protocol.json')
        for name in ['protocol.json', 'manifest.json', 'batch_summary.json']:
            hashes[str((root/name).relative_to(PROJECT))] = sha(root/name)
        batch = read(root/'batch_summary.json')
        assert batch.get('all_passed', batch['passed'] == batch['planned'])
        for path in sorted(root.glob('*/summary.json')):
            folder = path.parent
            summary = read(path)
            assert summary['status'] == 'passed' and all(summary['checks'].values())
            frames = [json.loads(x) for x in (folder/'frames.jsonl').read_text(encoding='utf-8').splitlines()]
            report_name = 'reports.jsonl' if cohort == 'old_source24' else 'reports.json'
            for name in ['summary.json', 'frames.jsonl', report_name]:
                hashes[str((folder/name).relative_to(PROJECT))] = sha(folder/name)
            normalized = []
            native = Candidate(protocol['eie_features'], native_old=cohort == 'old_source24')
            checked = 0
            for original in frames:
                if 'signals' not in original:
                    continue
                row = {'begin': original.get('begin_seconds', original['end_seconds']-original['interval_seconds']),
                       'end': original['end_seconds'], 'observed': original['observed_seconds'],
                       'seconds': original['interval_seconds'], 'valid': original['valid'],
                       'rates': original['rates'], 'original': original}
                actual = native.update(row)
                expected = original['signals']
                assert actual['state'] == expected['state']
                if expected['state'] == 'baseline_ready':
                    for k in protocol['eie_features']:
                        close(native.base[k], summary['baseline'][k])
                if expected['state'] == 'observed':
                    previous = expected['eie']['absolute'] if cohort == 'old_source24' else {
                        'raw': expected['raw_eie'], 'value': expected['eie'], 'ucl': expected['ucl'],
                        'ready': expected['ucl_ready']}
                    for k in ['raw', 'value', 'ucl']:
                        close(actual[k], previous[k])
                    assert actual['ready'] == previous['ready']
                    checked += 1
                normalized.append(row)
            t_qps = summary.get('high_write_seconds', summary.get('qps_write_seconds'))
            t_external = summary.get('external_ready_seconds')
            exit_time = summary.get('exit_seconds', summary.get('LC_exit_seconds'))
            actions = summary.get('actions', [])
            censor = min(a['start_seconds'] for a in actions) if actions else exit_time
            case = summary['case']
            ext = case.get('external', 'none')
            high = case['high_qps']
            group = ('mixed_'+ext if ext != 'none' and high > 600 else
                     ext+'_only' if ext != 'none' else 'QPS_only' if high > 600 else 'normal')
            event = t_external if ext != 'none' else t_qps
            result.append({'cohort': cohort, 'case': case['id'], 'seed': case['seed'],
                'group': group, 'external': ext, 'high_qps': high,
                'cores': case.get('initial_cores', 3), 'event': event, 'qps_event': t_qps,
                'external_event': t_external, 'exit': exit_time, 'censor': censor,
                'summary': summary, 'protocol': protocol, 'frames': normalized,
                'prefix_only': cohort == 'current_prefix9'})
            native_checks.append({'cohort': cohort, 'case': case['id'], 'formula_frames': checked,
                                  'native_rule': 'zeroEWMA/smoothed-window' if cohort == 'old_source24' else 'firstraw/raw-window'})
    assert len(result) == 45
    for key, count in [('old_source24', 24), ('fixed_resource12', 12), ('current_prefix9', 9)]:
        assert sum(r['cohort'] == key for r in result) == count
    return result, hashes, native_checks


def replay(case, features, denominator=None):
    detector = Candidate(features, denominator)
    result = []
    for f in case['frames']:
        if f['end'] > case['censor']:
            break
        result.append({**f, 'detector': detector.update(f)})
    return result


def event_metrics(case, name, rows, horizon):
    event = case['event']
    window = [r for r in rows if r['begin'] >= event and r['end'] <= event+horizon]
    ready = [r for r in window if r['detector']['ready']]
    seconds = sum(r['seconds'] for r in ready)
    prior = [r for r in rows if r['observed'] < event and r['detector']['ready']]
    carry = bool(prior and prior[-1]['detector']['alarm'])
    local, first, first_fresh = 0, None, None
    last = None
    for r in window:
        good = r['detector'].get('above', False) and r['detector']['ready']
        if last is not None and r['begin']-last > .05:
            local = 0
        last = r['end']
        local = local+1 if good else 0
        if local >= 3 and r['detector']['alarm'] and r['observed'] <= event+horizon:
            if first is None:
                first = r['observed']-event
            if r['detector']['new_alarm'] and first_fresh is None:
                first_fresh = r['observed']-event
    known = seconds/horizon >= .8 and case['censor'] >= event+horizon
    return {'cohort': case['cohort'], 'case': case['case'], 'group': case['group'],
        'cores': case['cores'], 'high_qps': case['high_qps'], 'seed': case['seed'],
        'candidate': name, 'horizon_seconds': horizon, 'status': 'observed' if known else 'unknown_coverage',
        'time_coverage': min(1., seconds/horizon), 'ready_frames': len(ready),
        'alarm_frames': sum(bool(r['detector']['alarm']) for r in ready),
        'carryin_alarm': carry, 'postevent_confirmation': first is not None,
        'fresh_confirmation': first_fresh is not None, 'confirmation_delay_seconds': first,
        'fresh_delay_seconds': first_fresh, 'censor_seconds': case['censor']}


def feature_responses(case, pool):
    prefix = [r for r in case['frames'] if r['valid']][:20]
    assert len(prefix) == 20
    at = max(x for x in [case['qps_event'], case['external_event']] if x is not None)
    frames = [r for r in case['frames'] if r['valid'] and r['begin'] >= at+2
              and r['end'] <= min(at+30, case['censor'])]
    output = []
    original = case['protocol']['eie_features']
    terms = {k: [] for k in pool}
    for k in pool:
        values = [r['rates'][k] for r in prefix]
        mu = float(np.mean(values))
        assert mu >= 0
        changes = [(r['rates'][k]-mu)/max(mu, 1.) for r in frames]
        terms[k] = changes
        if k in case['summary']['baseline']:
            close(mu, case['summary']['baseline'][k])
        output.append({'cohort': case['cohort'], 'case': case['case'], 'group': case['group'],
            'high_qps': case['high_qps'], 'cores': case['cores'], 'seed': case['seed'],
            'feature': k, 'baseline': mu, 'baseline_cv': float(np.std(values)/mu) if mu else None,
            'floored': mu < 1, 'post_frames': len(frames),
            'signed_mean': float(np.mean(changes)) if changes else None,
            'abs_mean': float(np.mean(np.abs(changes))) if changes else None,
            'signed_median': float(np.median(changes)) if changes else None,
            'raw_EIE_abs_share': None})
    total = sum(np.sum(np.abs(terms[k])) for k in original)
    for row in output:
        if row['feature'] in original and total:
            row['raw_EIE_abs_share'] = float(np.sum(np.abs(terms[row['feature']]))/total)
    return output


def aggregate(metrics):
    groups = []
    keys = sorted({(r['cohort'], r['cores'], r['group'], r['high_qps'], r['candidate'], r['horizon_seconds']) for r in metrics})
    for cohort, cores, group, qps, candidate, horizon in keys:
        rows = [r for r in metrics if (r['cohort'], r['cores'], r['group'], r['high_qps'], r['candidate'], r['horizon_seconds']) == (cohort, cores, group, qps, candidate, horizon)]
        observed = [r for r in rows if r['status'] == 'observed']
        groups.append({'cohort': cohort, 'cores': cores, 'group': group, 'high_qps': qps,
            'candidate': candidate, 'horizon_seconds': horizon, 'physical_runs': len(rows),
            'observed_runs': len(observed), 'unknown_runs': len(rows)-len(observed),
            'confirmed_runs': sum(r['postevent_confirmation'] for r in observed),
            'fresh_confirmed_runs': sum(r['fresh_confirmation'] for r in observed),
            'carryin_runs': sum(r['carryin_alarm'] for r in observed)})
    return groups


def invariance_check():
    features = ['a', 'b']
    a, b = Candidate(features, 'instructions'), Candidate(features)
    for i in range(60):
        scale = 1 if i < 40 else 3
        f = {'rates': {'a': 100.*scale, 'b': 200.*scale, 'instructions': 1000.*scale},
             'valid': True, 'begin': float(i), 'end': float(i+1)}
        norm, native = a.update(f), b.update(f)
        if i >= 40:
            close(norm['raw'], 0)
            close(native['raw'], 2)
    return {'passed': True, 'synthetic_only': True,
            'check': 'Proportional rates cancel only in the explicit normalized expression; native units/floor preserved'}


def run(args):
    plan = read(HERE/'plan.json')
    data, hashes, native_checks = load_data(plan)
    original = data[0]['protocol']['eie_features']
    pool = list(dict.fromkeys(original+data[0]['protocol']['iie_features']+['cpu-cycles', 'instructions']))
    assert len(pool) == 22
    candidates = {'original10': (original, None),
        'without_software3': ([x for x in original if x not in SOFTWARE], None),
        'without_smc': ([x for x in original if x != SMC], None),
        'without_software3_and_smc': ([x for x in original if x not in SOFTWARE and x != SMC], None)}
    diagnostics = {'single_'+x: ([x], None) for x in original}
    all_metrics, traces = [], []
    for name, (features, denominator) in {**candidates, **diagnostics}.items():
        for case in data:
            rows = replay(case, features, denominator)
            all_metrics.extend(event_metrics(case, name, rows, n) for n in [15, 30])
            if name in candidates:
                for r in rows:
                    d = r['detector']
                    if d['state'] == 'observed':
                        traces.append({'cohort': case['cohort'], 'case': case['case'], 'candidate': name,
                            'end_seconds': r['end'], 'observed_seconds': r['observed'],
                            **{k: d[k] for k in ['raw', 'value', 'ucl', 'ready', 'above', 'alarm', 'new_alarm']}})
    primary = [r for r in all_metrics if r['horizon_seconds'] == 15 and not r['candidate'].startswith('single_')
               and r['cohort'] != 'current_prefix9']
    # No searched subset family is accepted merely for becoming silent.
    viable = []
    for name in candidates:
        if name == 'original10':
            continue
        negative = [r for r in primary if r['candidate'] == name and r['group'] in ['normal', 'QPS_only']]
        keep = all(r['status'] == 'observed' and not r['postevent_confirmation'] for r in negative)
        for group in ['cpu_only', 'cache_only', 'memory_only']:
            selected = [r for r in primary if r['candidate'] == name and r['group'] == group]
            reference = [r for r in primary if r['candidate'] == 'original10' and r['group'] == group]
            keep = keep and all(r['status'] == 'observed' for r in selected)
            keep = keep and sum(r['fresh_confirmation'] for r in selected) >= sum(r['fresh_confirmation'] for r in reference)
        if keep:
            viable.append(name)
    expression_started = not viable
    if expression_started:
        for name, denominator in [('original10_per_instruction', 'instructions'), ('original10_per_cycle', 'cpu-cycles')]:
            candidates[name] = (original, denominator)
            for case in data:
                rows = replay(case, original, denominator)
                all_metrics.extend(event_metrics(case, name, rows, n) for n in [15, 30])
                for r in rows:
                    d = r['detector']
                    if d['state'] == 'observed':
                        traces.append({'cohort': case['cohort'], 'case': case['case'], 'candidate': name,
                            'end_seconds': r['end'], 'observed_seconds': r['observed'],
                            **{k: d[k] for k in ['raw', 'value', 'ucl', 'ready', 'above', 'alarm', 'new_alarm']}})
    features = [row for case in data for row in feature_responses(case, pool)]
    args.out.mkdir(parents=True, exist_ok=False)
    table(args.out/'per_run_events.csv', all_metrics)
    table(args.out/'event_groups.csv', aggregate(all_metrics))
    table(args.out/'feature_responses.csv', features)
    table(args.out/'candidate_traces.csv', traces)
    result = {'passed': True, 'plan_sha256': sha(HERE/'plan.json'), 'script_sha256': sha(Path(__file__)),
        'input_sha256': hashes, 'native_reconciliation': native_checks,
        'native_formula_frames': sum(r['formula_frames'] for r in native_checks),
        'candidate_definitions': {k: {'features': v[0], 'denominator': v[1]} for k, v in candidates.items()},
        'single_feature_diagnostics': list(diagnostics), 'subset_passed_development_gate': viable,
        'expression_stage_triggered': expression_started, 'invariance_check': invariance_check(),
        'groups': aggregate([r for r in all_metrics if not r['candidate'].startswith('single_')]),
        'scope': plan['role'], 'hardware_workload_launched': False}
    save(args.out/'screen_summary.json', result)
    print(json.dumps({'passed': True, 'native_formula_frames': result['native_formula_frames'],
          'physical_acquisitions': len(data), 'subset_passed': viable,
          'expression_stage': expression_started, 'out': str(args.out)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    run(parser.parse_args())
