"""QoS and original-paper BE throughput proxy from retained raw counters.

The proxy sums per-worker, per-interval IPC only when the aligned LC report
meets its QoS. It is not instructions/sec or fixed-input BE application throughput.
"""
import csv
import json
import math
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def derive(folder):
    from perf_frames import PerfFrames
    result, case = read(folder/'summary.json'), read(folder/'case.json')
    reports = read(folder/'reports.json')
    origin = result['measurement_origin_seconds']
    if result['status'] != 'passed' or origin is None:
        raise ValueError('Incomplete technical attempts cannot produce accepted QoS/throughput results')
    stop = origin + case['measurement_seconds']
    periods = []
    for previous, current in zip(reports, reports[1:]):
        begin, end = previous['observed_seconds'], current['observed_seconds']
        if begin < origin or end > stop or end <= begin:
            continue
        periods.append(dict(report_id=current['id'], begin_seconds=begin, end_seconds=end,
                            elapsed_seconds=end-begin, p99_ms=current['p99_ms'],
                            qos_met=current['p99_ms'] <= case['qos_ms'],
                            completed_requests=current['completed_since_last_report'],
                            completed_requests_per_second=current['completed_since_last_report']/(end-begin)))
    if not periods:
        raise ValueError('No complete measurement QoS intervals')
    samples, by_pressure = [], {}
    sessions = read(folder/'pressure_perf_sessions.json') if (folder/'pressure_perf_sessions.json').exists() else []
    for session in sessions:
        raw = PerfFrames(folder/session['folder']/'events.txt', ['cycles','instructions'], 10.).poll()
        applicable, usable = 0, 0
        for frame in raw:
            end = session['started_seconds'] + frame['perf_seconds']
            begin = end - frame['interval_seconds']
            complete = .8 <= frame['interval_seconds'] <= 1.5 and begin >= origin and end <= stop
            if not complete:
                continue
            applicable += 1
            report = next((r for r in reversed(reports) if r['observed_seconds'] <= end), None)
            counts = frame['events']
            valid = frame['valid'] and counts['cycles']['count'] is not None and counts['cycles']['count'] > 0
            joined = report is not None and 0 <= end-report['observed_seconds'] <= 1.5
            accepted = valid and joined
            if accepted:
                usable += 1
            ipc = counts['instructions']['count']/counts['cycles']['count'] if valid else None
            qos = report['p99_ms'] <= case['qos_ms'] if joined else None
            samples.append(dict(pressure=session['kind'], worker_pid=session['pid'],
                perf_folder=session['folder'], begin_seconds=begin, end_seconds=end,
                interval_seconds=frame['interval_seconds'], instructions=counts['instructions']['count'],
                cycles=counts['cycles']['count'], instructions_runtime=counts['instructions']['runtime_percent'],
                cycles_runtime=counts['cycles']['runtime_percent'], valid=accepted, IPC=ipc,
                report_id=report['id'] if joined else None, report_age_seconds=end-report['observed_seconds'] if joined else None,
                LC_P99_ms=report['p99_ms'] if joined else None, qos_met=qos,
                qos_gated_IPC=ipc if accepted and qos else 0. if accepted else None))
        if applicable < 20 or usable/applicable < .9:
            raise ValueError('Insufficient original-IPC counter/QoS coverage: ' + str(session))
    for event in case['pressure_events']:
        kind = event['kind']
        rows = [s for s in samples if s['pressure'] == kind and s['valid']]
        if not rows:
            raise ValueError('Missing BE IPC collection for ' + kind)
        by_pressure[kind] = dict(qos_gated_IPC_sum=math.fsum(s['qos_gated_IPC'] for s in rows),
                                 ungated_IPC_sum=math.fsum(s['IPC'] for s in rows),
                                 valid_worker_intervals=len(rows), qos_met_worker_intervals=sum(s['qos_met'] for s in rows),
                                 workers=len({s['worker_pid'] for s in rows}))
    total_completed = sum(p['completed_requests'] for p in periods)
    observed_duration = math.fsum(p['elapsed_seconds'] for p in periods)
    return dict(passed=True, application=case['application'], method=case['method'], seed=case['seed'],
        scenario=case['scenario'], qos_ms=case['qos_ms'], measurement_requests=result['measurement_requests'],
        measurement_P99_ms=result['pooled_p99_ms'], qos_periods=len(periods),
        violated_periods=sum(not p['qos_met'] for p in periods),
        qos_violation_ratio=sum(not p['qos_met'] for p in periods)/len(periods),
        report_completed_requests=total_completed, report_interval_seconds=observed_duration,
        LC_completed_requests_per_second=total_completed/observed_duration,
        BE_IPC_status='applicable' if by_pressure else 'not_applicable_no_BE_task',
        BE_qos_gated_IPC_sum=math.fsum(p['qos_gated_IPC_sum'] for p in by_pressure.values()) if by_pressure else None,
        BE_by_pressure=by_pressure, periods=periods, BE_worker_samples=samples,
        definition='Sum instructions/cycles per valid worker interval whose causal LC P99 report is <= QoS; no fill for missing data',
        normalization='At complete plot-group stage divide all methods/applications by the same group maximum; retain raw sums',
        QoS_alignment='Most recent LC period report observed by the counter interval end, age<=1.5s',
        warmup_and_precondition_excluded=True)


def export(folder):
    value = derive(folder)
    (folder/'qos_throughput.json').write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    for key, name in [('periods','qos_and_LC_throughput.csv'),('BE_worker_samples','BE_IPC_worker_intervals.csv')]:
        rows=value[key]
        if rows:
            with (folder/name).open('w',newline='') as handle:
                writer=csv.DictWriter(handle,fieldnames=list(rows[0]))
                writer.writeheader(); writer.writerows(rows)
    return {k:v for k,v in value.items() if k not in ('periods','BE_worker_samples')}
