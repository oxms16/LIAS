"""Independent NumPy reconstruction; never imports or reuses ActivePolicy."""
import argparse
import json
import math
import re
from collections import deque
from pathlib import Path
import numpy as np
from design import HERE, read, save, sha, parameters, cases, validate_cases, allocation


def equal(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return a == b
    if isinstance(a, (float, int)) and isinstance(b, (float, int)):
        return math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-11)
    return a == b


def formula_audit(frames, p):
    features = list(dict.fromkeys(p['eie_features']+p['iie_features']))
    history, baseline, window, z, count = [], None, deque(maxlen=p['ucl_window']), None, 0
    for f in frames:
        if 'signals' not in f:
            continue
        assert f['kind'] == 'main' and f['eligible_roi'] and not f['suppress_detector']
        s = f['signals']
        if not f['valid']:
            assert s['state'] == 'invalid'
            continue
        r = f['rates']
        if baseline is None:
            history.append([r[n] for n in features])
            if len(history) < p['baseline_frames']:
                assert s['state'] == 'fitting'
                continue
            baseline = dict(zip(features, np.mean(history, axis=0)))
            assert s['state'] == 'baseline_ready' and equal(s['baseline'], baseline)
            continue
        terms = {n: (r[n]-baseline[n])/max(baseline[n], p['floor_native_units_per_second']) for n in features}
        raw = float(np.mean([abs(terms[n]) for n in p['eie_features']]))
        z = raw if z is None else p['alpha']*raw+(1-p['alpha'])*z
        window.append(raw)
        ucl = float(np.mean(window)+p['ucl_L']*(np.std(window)+1e-6)*np.sqrt(p['alpha']/(2-p['alpha'])))
        assert s['state'] == 'observed' and s['ucl_ready'] == (len(window) == p['ucl_window'])
        assert equal(s['terms'], terms)
        assert all(equal(s[k], v) for k, v in [('raw_eie', raw), ('eie', z), ('ucl', ucl),
                                               ('iie', float(np.mean([terms[n] for n in p['iie_features']])) )])
        count += 1
    return baseline, count


def replay_policy(frames, actions, p, tau0, strategy):
    """Independent reconstruction with NumPy Q95,weighted tau,and half-up CPU steps."""
    settings, features = p['closedloop_spec'], p['iie_features']
    floor, k = p['floor_native_units_per_second'], p['consecutive']
    n, tolerance, beta = settings['fit_frames'], settings['maximum_contiguous_gap_seconds'], settings['smoothing_beta']
    base0 = None
    tau, epochs, streak, last, ticket_id, cores, pending = tau0, [], 0, None, 1, 3, None
    indexed = {a['trigger_frame_id']: a for a in actions}
    assert len(indexed) == len(actions)
    applied, observed = 0, 0
    for f in frames:
        if 'signals' not in f:
            assert 'policy' not in f
            continue
        assert pending is None
        s, rates = f['signals'], f['rates']
        frame_id, begin, end, now = (f[key] for key in ['stream_frame_id', 'begin_seconds', 'end_seconds', 'observed_seconds'])
        if s['state'] == 'baseline_ready':
            base0 = {key: s['baseline'][key] for key in features}
        value, phase, ready, member, gap, boundary = None, 'initial', False, False, 0., tau
        update_kind = None
        good = (s['state'] == 'observed' and f['valid'] and base0 is not None
                and all(np.isfinite(rates[key]) and rates[key] >= 0 for key in features))
        if not good:
            phase = 'invalid' if s['state'] == 'invalid' else 'initial'
            streak, last = 0, None
        else:
            if last is not None:
                assert end > last and begin >= last-tolerance
                gap = max(0., begin-last)
                if gap > tolerance:
                    streak = 0
            last = end
            value = float(np.mean([(rates[key]-base0[key])/max(base0[key], floor) for key in features]))
            if not epochs:
                phase, ready = 'pre_action', bool(s['ucl_ready'])
            elif begin < epochs[-1]['verified_seconds']+settings['transition_seconds']:
                phase = 'transition'
            elif strategy == 'S0':
                phase, ready = 'active', True
            elif len(epochs[-1]['fit']) < n:
                phase, member = 'learning', True
                e = epochs[-1]
                e['fit'].append({'frame_id': frame_id, 'begin_seconds': begin, 'end_seconds': end,
                                 'observed_seconds': now, 'rates': {key: rates[key] for key in features}})
                if len(e['fit']) == n:
                    data = np.array([[row['rates'][key] for key in features] for row in e['fit']])
                    b0 = np.array([base0[key] for key in features])
                    candidate = float(np.quantile(np.mean((data-b0)/np.maximum(b0, floor), axis=1), settings['quantile']))
                    e.update(fit_end=end, fit_observed=now, baseline_after=dict(base0), candidate_tau=candidate)
                    prior = tau
                    tau = float(np.dot([1-beta, beta], [tau, candidate])) if strategy == 'S3' else candidate
                    update_kind = 'fit_initial_smooth' if strategy == 'S3' else 'fit_replace'
                    e['tau_updates'].append({'frame_id': frame_id, 'observed_seconds': now,
                        'before': prior, 'candidate': candidate, 'after': tau, 'kind': update_kind})
                    e['tau_after'] = tau
            else:
                assert begin >= epochs[-1]['fit_end']-1e-9 and now >= epochs[-1]['fit_observed']
                phase, ready = 'active', True
        above = bool(ready and value > boundary)
        streak = min(k, streak+1) if above else 0
        alarm = bool(ready and streak >= k)
        ticket = None
        if alarm and cores < p['max_cores']:
            remaining, ratio, reason, requested = p['max_cores']-cores, None, 'not_applicable', 1
            if strategy == 'S4':
                if boundary <= 0:
                    reason = 'nonpositive_tau_plus1_fallback'
                else:
                    ratio = value/boundary
                    if np.isfinite(ratio):
                        requested = max(1, int(np.floor(ratio+.5)))
                        reason = 'positive_ratio_half_up'
                    else:
                        ratio, requested, reason = None, None, 'overflow_saturate_remaining_budget'
            step = remaining if requested is None else min(requested, remaining)
            ticket = {'id': ticket_id, 'trigger_frame_id': frame_id, 'strategy': strategy,
                      'from_cores': cores, 'to_cores': cores+step, 'from_ways': 8, 'to_ways': 8,
                      'changes_resources': True, 'eie_branch': False, 'iie_branch': True, 'needs_rf': False,
                      'value': value, 'threshold': boundary, 'trigger_end_seconds': end,
                      'ratio': ratio, 'ratio_status': reason, 'requested_cpu_step': requested,
                      'remaining_budget': remaining, 'iie_cpu_step': step}
            ticket_id += 1
        elif good and ready and strategy == 'S3' and epochs:
            candidate = epochs[-1]['candidate_tau']
            prior = tau
            tau = float(np.dot([1-beta, beta], [tau, candidate]))
            update_kind = 'future_smooth'
            epochs[-1]['tau_updates'].append({'frame_id': frame_id, 'observed_seconds': now,
                'before': prior, 'candidate': candidate, 'after': tau, 'kind': update_kind})
        expect = {'strategy': strategy, 'phase': phase, 'ready': ready, 'fit_member': member,
                  'epoch': len(epochs), 'value': value, 'threshold': boundary,
                  'tau_after_observation': tau, 'tau_update_kind': update_kind,
                  'candidate_tau': epochs[-1]['candidate_tau'] if epochs else None,
                  'above': above, 'streak': streak, 'alarm': alarm, 'at_cap': cores == p['max_cores'],
                  'gap_seconds': gap, 'ticket': ticket}
        assert equal(f['policy'], expect), (strategy, frame_id, f['policy'], expect)
        assert equal(f.get('ticket'), ticket)
        observed += 1
        if ticket is not None:
            if frame_id not in indexed:
                pending = ticket
                continue
            action = indexed[frame_id]
            assert all(equal(action[key], val) for key, val in ticket.items())
            assert action['verified'] and end <= now <= action['start_seconds'] <= action['verified_seconds']
            assert equal(tau, action['threshold'])
            e = {key: action[key] for key in ['id', 'trigger_frame_id', 'from_cores', 'to_cores', 'start_seconds', 'verified_seconds']}
            e.update(baseline_before=dict(base0), tau_before=tau, fit=[], candidate_tau=None,
                     fit_end=None, fit_observed=None, baseline_after=None, tau_after=None, tau_updates=[])
            epochs.append(e)
            streak, last, cores = 0, None, action['to_cores']
            applied += 1
    assert applied == len(actions)
    return {'strategy': strategy, 'baseline0': base0, 'baseline': base0, 'tau0': tau0,
            'tau': tau, 'beta': beta, 'epochs': epochs, 'pending': pending}, observed


def audit_readback(record, cores):
    cpus = set()
    for part in record['resources']['cpuset'].split(','):
        ends = part.split('-')
        cpus.update(range(int(ends[0]), int(ends[-1])+1))
    assert cpus == set(range(cores))
    assert record['resources']['memory_limit'] == 16*1024**3 and record['resources']['cpu_quota'] == 0
    assert record['numa'] == '0'
    socket0 = record['CAT'].split('L3CA COS definitions for Socket 1:')[0]
    assert int(re.search(r'L3CA COS1 => MASK (0x[0-9a-f]+)', socket0)[1], 16) == 0xff000
    assert int(re.search(r'L3CA COS2 => MASK (0x[0-9a-f]+)', socket0)[1], 16) == 0xfff
    for cpu in range(10):
        assert re.search(rf'Core {cpu},[^\n]*=> COS{1 if cpu < cores else 2}\b', record['CAT'])


def audit(root):
    from support import identities, calibration, prerequisite
    from clock_guard import inspect_latencies
    p, manifest, batch = read(root/'protocol.json'), read(root/'manifest.json'), read(root/'batch_summary.json')
    validate_cases(p['cases'], p['phase'])
    assert manifest['closedloop_sources'] == identities() and manifest['calibration'] == calibration()
    assert manifest['prerequisites'] == prerequisite()
    assert equal(p, {**parameters(), 'phase': p['phase'], 'cases': cases(p['phase']), 'tau': manifest['calibration']['tau']})
    assert manifest['qualification'] == ({'qualification_sha256': sha(HERE/'readiness.json')} if p['phase'] == 'evaluation' else None)
    assert batch['all_passed'] and batch['planned'] == batch['completed'] == len(p['cases'])
    records, owners = [], set()
    for c in p['cases']:
        d = root/c['id']
        r, m = read(d/'summary.json'), read(d/'manifest.json')
        assert r['case'] == c and read(d/'case.json') == c and read(d/'effective_protocol.json') == parameters(c)
        assert r['status'] == 'passed' and all(r['checks'].values()) and r['failure'] is None
        assert m['source_identities'] == identities() and m['owner'] not in owners
        owners.add(m['owner'])
        assert r['tau'] == p['tau'] and r['RF_calls'] == 0 and not read(d/'RF_gaps.json')
        assert r['BE_start_event'] is r['BE_final_state'] is None
        raw = np.fromfile(d/'captured/lats.bin', dtype=np.uint64).reshape(-1, 3)
        assert len(raw) == r['requests'] and abs(len(raw)-r['expected_requests']) <= 9
        assert r['expected_requests'] == 600*c['switch_seconds']+c['high_qps']*c['high_seconds']
        assert sha(d/'captured/lats.bin') == r['latency_sha256'] != sha(d/'original_app_files/lats.bin')
        assert equal(float(np.percentile(raw[:, 2], 99))/1e6, r['pooled_p99_ms'])
        reports = read(d/'reports.json')
        clock = inspect_latencies(raw, r['LC_exit_seconds'], reports)
        assert clock['passed'] and clock == r['clock_integrity'] == read(d/'clock_integrity.json')
        assert reports == [json.loads(x) for x in (d/'report_samples.jsonl').read_text().splitlines()]
        stats = read(d/'reporter_stats.json')
        assert stats['independent_from_control'] and stats['error'] is None and stats['polls'] == len(stats['poll_times_seconds'])
        assert equal(max(np.diff(stats['poll_times_seconds']), default=0.), stats['maximum_poll_gap_seconds'])
        assert stats['maximum_poll_gap_seconds'] <= p['maximum_report_poll_gap_seconds']
        high = [x for x in reports if x['observed_seconds'] >= r['qps_write_seconds']+p['phase_guard_seconds']]
        assert len(reports) == r['report_count'] and len(high) == r['high_report_count']
        for target in p['reference_qos_ms']:
            assert equal(sum(x['p99_ms'] > target for x in high)/len(high), r[f'high_violation_ratio_{target}ms'])
        frames = [json.loads(x) for x in (d/'frames.jsonl').read_text().splitlines()]
        assert [f['stream_frame_id'] for f in frames] == list(range(len(frames)))
        baseline, formula_count = formula_audit(frames, p)
        assert equal(baseline, r['baseline'])
        actions = read(d/'actions.json')
        assert actions == r['actions'] and len(actions) <= 3
        snapshot, policy_count = replay_policy(frames, actions, p, p['tau'], c['strategy'])
        assert equal(snapshot, r['policy_parameters']) and equal(snapshot, read(d/'policy_parameters.json'))
        decisions = [json.loads(x) for x in (d/'decisions.jsonl').read_text().splitlines()]
        tickets = [f['ticket'] for f in frames if 'ticket' in f]
        assert len(decisions) == len(tickets)
        for t, decision in zip(tickets, decisions):
            assert all(equal(decision[key], v) for key, v in t.items())
            assert decision['RF'] is None and not decision['observer_only']
        if snapshot['pending'] is not None:
            assert decisions[-1]['cancelled_at_application_end'] and decisions[-1]['id'] == snapshot['pending']['id']
            assert r['LC_exit_seconds'] >= decisions[-1]['resolved_seconds']
        else:
            assert len(decisions) == len(actions)
        audit_readback(read(d/'initial_readback.json'), 3)
        assert read(d/'initial_allocation.json')['partition']['cores'] == 3
        previous, current_cores = r['roi_seconds'], 3
        for i, a in enumerate(actions, 1):
            assert a['from_cores'] == current_cores and a['to_cores'] == current_cores+a['iie_cpu_step'] <= 6
            assert a['iie_cpu_step'] >= 1 and (a['from_ways'], a['to_ways']) == (8, 8)
            if c['strategy'] != 'S4':
                assert a['iie_cpu_step'] == 1
            current_cores = a['to_cores']
            assert previous <= a['start_seconds'] <= a['verified_seconds'] <= r['LC_exit_seconds']
            previous = a['verified_seconds']
            part = a['partition']
            assert part['cores'] == a['to_cores'] and int(part['lc_mask'], 16) == 0xff000 and int(part['be_mask'], 16) == 0xfff
            rb = read(d/f'action_{i:02d}_readback.json')
            assert rb['observed_seconds'] >= a['verified_seconds']
            audit_readback(rb, a['to_cores'])
        driver = read(d/'driver_events.json')
        assert len(driver) == 1 and driver[0]['kind'] == 'qps' and driver[0]['requested_qps'] == c['high_qps']
        assert driver[0]['write_method'] == 'atomic_replace' and r['qps_write_seconds'] == driver[0]['observed_seconds']
        assert driver[0]['start_seconds']-driver[0]['roi_seconds']-driver[0]['scheduled_roi_seconds'] <= p['maximum_driver_start_lateness_seconds']
        assert r['UCL_ready_seconds'] < driver[0]['start_seconds']
        assert all(x['kind'] == 'main' and x['returncode'] in [0, 130, -2] for x in read(d/'sessions.json'))
        assert r['checks']['restored'] and all(r['restoration']['files'].values())
        records.append({'case': c['id'], 'strategy': c['strategy'], 'requests': len(raw), 'actions': len(actions),
                        'formula_frames': formula_count, 'policy_frames': policy_count, 'core_seconds': allocation(r)})
    assert read(root/'final_state_audit.json')['passed']
    return {'passed': True, 'runs': records,
            'totals': {key: sum(r[key] for r in records) for key in ['requests', 'actions', 'formula_frames', 'policy_frames']},
            'scope': 'All independent physical trials,raw latency/common formulas/active policy replay/per-action resource readback/source and restoration;no favorable-result filtering'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError('Preserve prior audit')
    result = audit(args.root.resolve())
    save(args.out, result)
    print(json.dumps({'passed': True, **result['totals']}))
