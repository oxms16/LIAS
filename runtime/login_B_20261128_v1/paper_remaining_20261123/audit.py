"""Audit raw perf, consumed reports, formulas, RF and native completed work."""
import argparse
import json
import math
import re
import struct
from pathlib import Path
from statistics import stdev
import numpy as np
from common import HERE, read, save, sha
from perf_frames import PerfFrames
from rf_inference import FrozenRF


def close(a, b):
    if a is None or b is None:
        assert a is b, (a, b)
    else:
        assert math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-9), (a, b)


def native_work(folder, case):
    if not case['BE']:
        return None
    state = read(folder / 'BE_final_state.json')
    if case['stage'] == 'B':
        assert not state['OOMKilled']
        return {'scope': 'timed_repeating_detection_pressure_no_throughput_claim'}
    assert not state['Running'] and state['ExitCode'] == 0 and not state['OOMKilled']
    log = (folder / 'BE.log').read_text()
    matches = re.findall(r'^LIAS_BE_METRICS (\{.*\})$', log, re.MULTILINE)
    assert len(matches) == 1, 'One complete native work item required'
    metrics = json.loads(matches[0])
    assert metrics['exit_code'] == 0
    seconds = (metrics['end_monotonic_ns'] - metrics['begin_monotonic_ns']) / 1e9
    assert seconds > 0
    close(seconds, metrics['wall_seconds'])
    if case['BE'] == 'FM':
        assert re.findall(r'^transaction number is (\d+)\s*$', log, re.MULTILINE) == ['250000']
        units, unit = 250000, 'transactions/s'
    elif case['BE'] == 'SC':
        lines = [line.strip() for line in (folder / 'centres.txt').read_text().splitlines() if line.strip()]
        assert len(lines) % 3 == 0 and 10 <= len(lines) // 3 <= 20
        close(sum(float(lines[n + 1]) for n in range(0, len(lines), 3)), 1000000.)
        assert all(len(lines[n + 2].split()) == 128 for n in range(0, len(lines), 3))
        assert all(math.isfinite(float(value)) for n in range(0, len(lines), 3) for value in lines[n + 2].split())
        units, unit = 1000000, 'points/s'
    else:
        actual_args = read(folder / 'BE_command.json')['args']
        assert actual_args[1:3] == ['16', '500'], 'FA work and thread count must match the declared native task'
        data = (folder / 'out.fluid').read_bytes()
        density, particles = struct.unpack('<fi', data[:8])
        assert density == 720. and particles == 501642 and len(data) == 8 + particles * 36
        assert np.isfinite(np.frombuffer(data, dtype='<f4', offset=8)).all()
        assert 'Saving file' in log
        units, unit = 500, 'frames/s'
    origin = read(folder / 'time_origin.json')['monotonic_seconds']
    begin, end = metrics['begin_monotonic_ns'] / 1e9 - origin, metrics['end_monotonic_ns'] / 1e9 - origin
    summary = read(folder / 'summary.json')
    overlap = max(0., min(end, summary['LC_exit_seconds']) - max(begin, summary['ROI_seconds']))
    rises = [event for event in read(folder / 'driver_events.json') if event['kind'] == 'qps']
    assert rises and begin <= rises[0]['observed_seconds'] <= end, 'BE must cover the actual QPS rise'
    return {'work_units': units, 'unit': unit, 'wall_seconds': seconds, 'throughput': units / seconds,
            'LC_overlap_seconds': overlap, 'LC_overlap_fraction_of_BE': overlap / seconds, 'metrics': metrics}


def formulas(folder, frames, spec):
    protocol = read(folder / 'effective_protocol.json')
    events = protocol['monitor_events']
    case_path = folder / 'case.json'
    case = read(case_path) if case_path.exists() else {}
    # Shared EIE/A counters do not enable IIE in an EIE-only variant.
    iie_disabled = case.get('stage') in ('B', 'baseline') or (
        case.get('stage') == 'F' and case.get('variant') == 'EIE+A+RF')
    iie_features = [] if iie_disabled else [name for name in (spec['iie_features'] or []) if name in events]
    features = list(dict.fromkeys(spec['eie_features'] + iie_features))
    reference, window, z = [], [], None
    reports = {row['id']: row for row in read(folder / 'reports.json')}
    actions = read(folder / 'actions.json')
    count = 0
    for f in frames:
        if not f['eligible_roi'] or f['suppress_detector'] or f['kind'] != 'main':
            continue
        means = {p: sum(r[p] for r in reference) / 20 for p in features} if len(reference) == 20 else None
        prior_actions = [a['verified_seconds'] for a in actions if a['verified_seconds'] <= f['reference_read_seconds']]
        last_action = max(prior_actions) if prior_actions else None
        if 'half_iie' in f and means and f['valid'] and f.get('full_interval', False) and (last_action is None or f['begin_seconds'] >= last_action):
            terms = [(f['rates'][p] - means[p]) / means[p] for p in iie_features if means[p] > 0]
            close(f['half_iie']['iie'], sum(map(abs, terms)) / len(terms) if terms else None)
        if f.get('reference_report_id') is not None:
            report = reports[f['reference_report_id']]
            assert report['published_seconds'] <= f['reference_read_seconds']
            assert report['observed_seconds'] <= f['end_seconds']
        if 'signals' not in f:
            continue
        signal = f['signals']
        physical = f
        if 'paired_frame_id' in f:
            first = frames[f['paired_frame_id']]
            seconds = first['interval_seconds'] + f['interval_seconds']
            rates = {p: (first['events'][p]['count'] + f['events'][p]['count']) / seconds for p in events} if f['valid'] and first['valid'] else None
            physical = {**f, 'begin_seconds': first['begin_seconds'], 'rates': rates}
        rates = physical['rates'] if physical['valid'] else None
        pc_valid = bool(rates is not None and physical.get('full_interval', False)
            and math.isfinite(physical['begin_seconds']) and math.isfinite(physical['end_seconds'])
            and 0 <= physical['begin_seconds'] < physical['end_seconds'] <= f['reference_read_seconds']
            and all(p in rates and math.isfinite(rates[p]) and rates[p] >= 0 for p in features)
            and (last_action is None or physical['begin_seconds'] >= last_action))
        if not pc_valid:
            rates = None
        if means is not None and rates is not None:
            for p in features:
                close(signal['reference'][p], means[p])
            values = [abs((rates[p] - means[p]) / means[p]) for p in spec['eie_features'] if means[p] > 0]
            raw = sum(values) / len(values) if values else None
            close(signal['raw_eie'], raw)
            values_i = [abs((rates[p] - means[p]) / means[p]) for p in iie_features if means[p] > 0]
            close(signal['iie'], sum(values_i) / len(values_i) if values_i else None)
            if raw is not None:
                z = raw if z is None else .3 * raw + .7 * z
                window = (window + [z])[-20:]
                ucl = sum(window) / 20 + 3 * math.sqrt(.3 / 1.7) * stdev(window) if len(window) == 20 else None
                close(signal['eie'], z)
                close(signal['ucl'], ucl)
        report = reports.get(f.get('reference_report_id'))
        if report:
            assert report['published_seconds'] <= f['reference_read_seconds']
            assert report['observed_seconds'] <= physical['end_seconds']
        prior_actions = [a['verified_seconds'] for a in actions if a['verified_seconds'] <= f['reference_read_seconds']]
        last_action = max(prior_actions) if prior_actions else None
        admitted = bool(rates is not None and physical.get('valid', False)
            and physical.get('full_interval', False)
            and math.isfinite(physical['begin_seconds']) and math.isfinite(physical['end_seconds'])
            and 0 <= physical['begin_seconds'] < physical['end_seconds'] <= f['reference_read_seconds']
            and all(p in rates and math.isfinite(rates[p]) and rates[p] >= 0 for p in features)
            and (last_action is None or physical['begin_seconds'] >= last_action))
        if 'reference_admitted' in signal:
            assert signal['reference_admitted'] == admitted
        if admitted:
            reference = (reference + [rates])[-20:]
        count += 1
    return count


def audit_case(folder):
    summary = read(folder / 'summary.json')
    assert summary['status'] == 'passed' and all(summary['checks'].values())
    assert read(folder / 'restoration.json')['passed']
    frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
    assert [f['stream_frame_id'] for f in frames] == list(range(len(frames)))
    sessions = read(folder / 'sessions.json')
    raw_count = 0
    for session in sessions:
        parser = PerfFrames(folder / session['folder'] / 'events.txt', session['events'], 10.)
        raw = parser.poll()
        recorded = [f for f in frames if f['segment'] == session['segment'] and f['kind'] == session['kind']]
        # Stop-tail observations deliberately suppressed after a runtime exception are
        # ineligible for a passing case; normally every emitted complete row is retained.
        assert len(raw) == len(recorded), (session['folder'], len(raw), len(recorded))
        for physical, logged in zip(raw, recorded):
            close(physical['perf_seconds'], logged['perf_seconds'])
            assert physical['events'] == logged['events']
        raw_count += len(raw)
    case = summary['case']
    protocol = read(folder / 'effective_protocol.json')
    observations = formulas(folder, frames, protocol['application']) if sessions else 0
    if case['stage'] in ('B', 'C', 'profile', 'baseline', 'selection'):
        assert not read(folder / 'actions.json') and not read(folder / 'RF_results.json')
    if case['stage'] == 'F':
        assert not read(folder / 'actions.json')
    if case['stage'] in ('B', 'C', 'E'):
        event = next((event for event in read(folder / 'driver_events.json') if event['kind'] == 'BE_start' or event['kind'] == 'qps'), None)
        if event:
            prior = [f for f in frames if f['end_seconds'] <= event['start_seconds'] and f.get('signals', {}).get('ucl_ready')]
            assert prior, 'No actual UCL readiness before the first input change'
    rf_results = read(folder / 'RF_results.json')
    if rf_results:
        forest = FrozenRF(HERE / 'models' / case['application'] / 'rf_arrays.npz')
        for rf in rf_results:
            matching = [f for f in frames if f['kind'] == 'rf' and abs(f['begin_seconds'] - rf['sample_begin_seconds']) < 1e-8]
            assert len(matching) == 1
            vector = [round(matching[0]['events'][p]['count']) for p in rf['features']]
            assert vector == rf['input_vector']
            predicted, probabilities, _ = forest.infer([vector])
            assert int(predicted[0]) == rf['prediction']
            assert np.allclose(probabilities[0], rf['probabilities'], rtol=1e-12, atol=1e-12)
    for plan in read(folder / 'decisions.json'):
        if plan.get('cancelled_at_application_end'):
            continue
        label = plan['RF']['prediction'] if plan['RF'] else None
        cpu = max(int(plan['iie_branch']), (1 if plan['growth'] < 1 else 2) if label == 1 else 0)
        ways = (2 if plan['growth'] < 1 else 4) if label in (2, 3) else 0
        assert plan['to_cores'] == min(6, plan['from_cores'] + cpu)
        assert plan['to_ways'] == min(12, plan['from_ways'] + ways)
        assert not plan.get('rf0_fallback_used', False)
    if (folder / 'policy_parameters.json').exists():
        for epoch in read(folder / 'policy_parameters.json')['active_iie']['epochs']:
            assert len(epoch['fit']) <= 10
            if len(epoch['fit']) == 10:
                candidate = float(np.quantile([sample['value'] for sample in epoch['fit']], .95))
                close(epoch['candidate_tau'], candidate)
                before = epoch['tau_before']
                for update in epoch['tau_updates']:
                    close(update['candidate'], candidate)
                    close(update['before'], before)
                    close(update['after'], .5 * before + .5 * candidate)
                    before = update['after']
    raw = np.fromfile(folder / 'captured/lats.bin', dtype=np.uint64).reshape(-1, 3)
    assert len(raw) == summary['requests']
    close(float(np.percentile(raw[:, 2], 99)) / 1e6, summary['pooled_p99_ms'])
    work = native_work(folder, case)
    answer = {'passed': True, 'case': case['id'], 'raw_perf_frames': raw_count,
              'formula_observations': observations, 'native_work': work, 'latency_sha256': sha(folder / 'captured/lats.bin')}
    save(folder / 'audit.json', answer)
    return answer


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    print(json.dumps(audit_case(args.folder)))
