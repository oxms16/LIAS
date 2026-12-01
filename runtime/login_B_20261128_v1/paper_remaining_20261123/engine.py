"""One owned trial: detection, productive BE control, or fixed-resource monitoring."""
import json
import resource
import subprocess
import time
import uuid
from pathlib import Path
import numpy as np
from common import HERE, command, read, save
from backend import Application, NativeBE, PerfSession, Reports, Resources
from policy import Monitor
from sampling import complete_pair, counter_rates


class InputDriver:
    def __init__(self, case, app, be, reports, origin, out):
        import threading
        self.case, self.app, self.be, self.reports, self.origin, self.out = case, app, be, reports, origin, out
        self.events, self.error = [], None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        pending = list(self.case['events'])
        try:
            while pending and not self.stop_event.wait(.02):
                roi = self.reports.roi
                if roi is None or time.monotonic() - self.origin - roi < pending[0]['seconds']:
                    continue
                event = pending.pop(0)
                before = time.monotonic() - self.origin
                if event['kind'] == 'qps':
                    self.app.qps(event['qps'])
                elif event['kind'] == 'BE_start':
                    self.be.start()
                elif event['kind'] == 'BE_stop':
                    self.be.stop()
                else:
                    raise ValueError(event)
                self.events.append({**event, 'start_seconds': before, 'observed_seconds': time.monotonic() - self.origin})
                save(self.out / 'driver_events.json', self.events)
        except Exception as exc:
            self.error = repr(exc)

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=35)
        if self.thread.is_alive():
            raise RuntimeError('Independent input driver did not stop')


def usage():
    own, children = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return {'runner_user_seconds': own.ru_utime, 'runner_system_seconds': own.ru_stime,
            'children_user_seconds': children.ru_utime, 'children_system_seconds': children.ru_stime,
            'runner_peak_rss_bytes': own.ru_maxrss * 1024}


def run_case(out, case, spec, tau, identity):
    out.mkdir(parents=True, exist_ok=False)
    owner = uuid.uuid4().hex
    app = Application(spec, owner)
    if app.pids():
        raise RuntimeError('LC already active; no mutation performed')
    initial_usage = usage()
    monitor = Monitor(spec, case, tau)
    save(out / 'case.json', case)
    save(out / 'effective_protocol.json', {'application': spec, 'tau0': tau,
        'policy_version': 'moving-reference-RF-BIC-20261123-v1', 'reference_samples': 20,
        'reference_qos_ms': spec['qos_ms'], 'mean_admission': 'previous_valid_full_seconds_with_online_visible_qualifying_P99',
        'aggregation': 'absolute_per_term_mean_direct_mu_skip_zero', 'UCL': 'smoothed_W20_current_ddof1_L3_alpha0.3_no_epsilon',
        'confirmation': 3, 'sampling': '1s_normal_500ms_x10_after_real_joint_action',
        'RF0_fallback': False, 'in_run_reclaim': False,
        'monitor_events': monitor.events if not monitor.off else [],
        'F_CPU_scope': 'runner_and_reaped_cli_perf_children_including_common_harness; report_off_and_paired_differences',
        'latency_P99_scope': 'all_harness_measurement_requests_including_reference_establishment; warmup_excluded_by_harness'})
    save(out / 'source_identity.json', identity)
    origin = time.monotonic()
    save(out / 'time_origin.json', {'monotonic_seconds': origin})
    elapsed = lambda: time.monotonic() - origin
    allocation = reports = driver = process = main = pid = be = None
    sessions, frames, actions, decisions, rf_results, gaps = [], [], [], [], [], []
    failure, cleanup_errors = None, []
    interval, pair = 1000, None
    algorithm_cpu = inference_cpu = 0.
    roi = exited = None
    trace = (out / 'frames.jsonl').open('w')

    def new_session(kind, events, sample_ms=1000):
        session = PerfSession(out, len(sessions), kind, events, pid, origin, sample_ms)
        sessions.append(session)
        return session

    def record(row, suppress=False):
        nonlocal pair, algorithm_cpu, roi
        row.update(stream_frame_id=len(frames), observed_seconds=elapsed(), suppress_detector=suppress)
        roi = reports.roi if reports else roi
        row['eligible_roi'] = roi is not None and row['begin_seconds'] >= roi + 1
        ticket = None
        if row['kind'] == 'main' and row['eligible_roi'] and not suppress:
            combined = None
            if interval == 500:
                if pair is not None and complete_pair(pair, row):
                    combined = {**row, 'begin_seconds': pair['begin_seconds'],
                                'interval_seconds': row['interval_seconds'] + pair['interval_seconds'],
                                'rates': counter_rates([pair, row], monitor.events)}
                    combined['valid'] = combined['rates'] is not None
                    row['paired_frame_id'] = pair['stream_frame_id']
                    pair = None
                else:
                    pair = row if row['valid'] and row['full_interval'] else None
            physical = combined if combined is not None else row
            report = reports.latest(physical['end_seconds']) if interval == 1000 or combined is not None else None
            row['reference_report_id'] = report['id'] if report else None
            row['reference_report_published_seconds'] = report['published_seconds'] if report else None
            row['reference_read_seconds'] = elapsed()
            before = time.process_time()
            observation = monitor.observe(row, report, allocation.cores, allocation.ways, half=interval == 500, combined=combined)
            algorithm_cpu += time.process_time() - before
            row.update(observation)
            ticket = observation.get('joint', {}).get('ticket')
        frames.append(row)
        trace.write(json.dumps(row) + '\n')
        trace.flush()
        return ticket

    def stop_main():
        nonlocal main
        if main is not None:
            for row in main.stop():
                record(row, suppress=True)
            main = None

    def classify(ticket):
        nonlocal main, pair, inference_cpu
        begin = elapsed()
        stop_main()
        monitor.gap()
        pair = None
        metadata = read(HERE / 'models' / case['application'] / 'model_identity.json')
        session = new_session('rf', metadata['RF_features'])
        selected = None
        try:
            deadline = time.monotonic() + 4.5
            while time.monotonic() < deadline:
                rows = session.poll()
                for row in rows:
                    record(row, suppress=True)
                full = [row for row in rows if row['full_interval']]
                if any(not row['valid'] for row in full):
                    raise RuntimeError('Fresh RF full interval failed PMU validity')
                if full:
                    selected = full[-1]
                    break
                if process.poll() is not None:
                    return None
                time.sleep(.04)
            if selected is None:
                raise TimeoutError('Fresh RF interval timed out')
            vector = [round(selected['events'][feature]['count']) for feature in metadata['RF_features']]
            before = time.process_time()
            pred, probability, votes = monitor.forest.infer([vector])
            inference_cpu += time.process_time() - before
            result = {'ticket_id': ticket['id'], 'prediction': int(pred[0]), 'input_vector': vector,
                'features': metadata['RF_features'], 'probabilities': probability[0].tolist(), 'votes': votes[0].tolist(),
                'sample_begin_seconds': selected['begin_seconds'], 'sample_end_seconds': selected['end_seconds'],
                'model_sha256': metadata['model_sha256'], 'returned_seconds': elapsed()}
            rf_results.append(result)
            save(session.out / 'prediction.json', result)
            return result
        finally:
            for row in session.stop():
                record(row, suppress=True)
            gaps.append({'begin_seconds': begin, 'end_seconds': elapsed(), 'reason': 'fresh_RF'})
            if process.poll() is None:
                main = new_session('main', monitor.events, interval)

    try:
        allocation = Resources(app, out)
        allocation.prepare()
        if case['BE']:
            be = NativeBE(case['BE'], owner, out, repeat=case['stage'] == 'B')
            be.prepare(','.join(map(str, range(spec['cores'], 10))))
        allocation.apply(spec['cores'], spec['ways'], be.name if be else None, shared=case['stage'] == 'B')
        app.qps(case['qps_trace'][0][1])
        initial_report = command(['docker', 'exec', app.name, 'cat', app.root + '/latency_of_last_second.txt'])
        with (out / 'application.log').open('w') as log:
            process = app.launch(case, log)
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                pids = app.pids()
                if len(pids) == 1:
                    pid = pids[0]
                    break
                if process.poll() is not None:
                    raise RuntimeError('LC exited during startup')
                time.sleep(.1)
            if pid is None:
                raise TimeoutError('Unique LC PID not found')
            if app.name in ('img-dnn', 'moses'):
                while len(list(Path(f'/proc/{pid}/task').glob('*'))) < spec['threads'] + 1:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(app.name + ' worker-pool readiness failed')
                    time.sleep(.05)
                save(out / 'worker_pool_ready.json', {'pid': pid,
                    'threads': len(list(Path(f'/proc/{pid}/task').glob('*'))),
                    'required_threads': spec['threads'] + 1, 'before_main_PMU': True})
            reports = Reports(app, origin, initial_report, out)
            reports.thread.start()
            driver = InputDriver(case, app, be, reports, origin, out)
            driver.thread.start()
            if app.name == 'specjbb':
                # The Java launcher creates its VM and workers after exec. Wait
                # for real harness telemetry before attaching inheritable PMU.
                while reports.roi is None:
                    if process.poll() is not None or reports.error or time.monotonic() >= deadline:
                        raise RuntimeError('Specjbb harness readiness failed')
                    time.sleep(.05)
                save(out / 'worker_pool_ready.json', {'pid': pid,
                    'threads': len(list(Path(f'/proc/{pid}/task').glob('*'))),
                    'first_report_seconds': reports.roi, 'before_main_PMU': True})
            if not monitor.off:
                main = new_session('main', monitor.events)
            heartbeat = 0.
            while process.poll() is None:
                if elapsed() > case['deadline_seconds']:
                    raise TimeoutError('LC run deadline; retained as incomplete')
                if driver.error or reports.error:
                    raise RuntimeError(driver.error or reports.error)
                roi = reports.roi
                if main:
                    if main.process.poll() is not None:
                        if not app.pids():
                            process.wait(timeout=5)
                            break
                        raise RuntimeError('Main perf session exited while LC active')
                    rows = main.poll()
                    for n, row in enumerate(rows):
                        ticket = record(row)
                        if not ticket:
                            continue
                        if n + 1 < len(rows):
                            for tail in rows[n + 1:]:
                                record(tail, suppress=True)
                        rf = classify(ticket) if ticket['needs_rf'] else None
                        if ticket['needs_rf'] and rf is None:
                            monitor.control.pending = None
                            decisions.append({**ticket, 'cancelled_at_application_end': True})
                            break
                        plan = monitor.control.resolve(ticket, rf['prediction'] if rf else None)
                        plan.update(RF=rf, resolved_seconds=elapsed(), observer_only=case['stage'] == 'F')
                        decisions.append(plan)
                        action = None
                        if plan['changes_resources'] and case['stage'] == 'E' and process.poll() is None:
                            before = elapsed()
                            readback = allocation.apply(plan['to_cores'], plan['to_ways'], be.name)
                            action = {**plan, 'start_seconds': before, 'verified_seconds': elapsed(), 'verified': True, 'readback': readback}
                            actions.append(action)
                        monitor.control.finish(plan, action)
                        if action:
                            monitor.signals.intervened(action['verified_seconds'])
                            if case['variant'] == 'joint':
                                stop_main()
                                interval, pair = 500, None
                                main = new_session('main', monitor.events, interval)
                        break
                if main and interval == 500 and len(monitor.control.s3.epoch['fit']) >= 10:
                    stop_main()
                    interval, pair = 1000, None
                    monitor.gap()
                    main = new_session('main', monitor.events)
                if be and driver.events:
                    state = be.state()
                    if state['OOMKilled']:
                        raise RuntimeError('BE OOM')
                    if state['Status'] == 'exited' and state['ExitCode'] != 0 and not be.planned_stop:
                        raise RuntimeError('Native BE exited unsuccessfully')
                if elapsed() - heartbeat >= 10:
                    save(out.parent / 'progress.json', {'case': case['id'], 'elapsed_seconds': elapsed(),
                        'actions': len(actions), 'RF_calls': len(rf_results), 'ordinal': case['ordinal'], 'planned': case['planned']})
                    heartbeat = elapsed()
                time.sleep(.06)
            exited = elapsed()
            stop_main()
            if process.wait(timeout=5) != 0:
                raise RuntimeError('Nonzero LC exit')
            driver.stop()
            if len(driver.events) != len(case['events']):
                raise RuntimeError('LC ended before all predeclared events')
            if be and case['stage'] == 'E':
                while be.state()['Running']:
                    if elapsed() > case['deadline_seconds']:
                        raise TimeoutError('BE drain deadline; retained as incomplete')
                    time.sleep(.2)
    except BaseException as exc:
        failure = {'type': type(exc).__name__, 'message': str(exc), 'censored_at_deadline': isinstance(exc, TimeoutError),
                   'command': getattr(exc, 'cmd', None), 'stderr': getattr(exc, 'stderr', None)}
    finally:
        for name, thing in [('driver', driver), ('reports', reports)]:
            if thing:
                try:
                    thing.stop()
                except Exception as exc:
                    cleanup_errors.append(name + ': ' + repr(exc))
        if process:
            try:
                app.terminate_owned(pid)
                process.wait(timeout=10)
            except Exception as exc:
                cleanup_errors.append('LC: ' + repr(exc))
        for session in sessions:
            try:
                session.stop()
            except Exception as exc:
                cleanup_errors.append('perf: ' + repr(exc))
        if be:
            try:
                be.capture_and_remove()
            except Exception as exc:
                cleanup_errors.append('BE: ' + repr(exc))
        try:
            restoration = allocation.restore() if allocation else {'passed': True, 'not_mutated': True}
        except Exception as exc:
            cleanup_errors.append('restore: ' + repr(exc))
            restoration = {'passed': False, 'errors': [repr(exc)]}
        trace.close()
        for name, value in [('actions', actions), ('decisions', decisions), ('RF_results', rf_results),
                            ('sessions', [s.record() for s in sessions]), ('gaps', gaps),
                            ('driver_events', driver.events if driver else [])]:
            save(out / (name + '.json'), value)
        save(out / 'restoration.json', {**restoration, 'cleanup_errors': cleanup_errors})
        if monitor.control:
            save(out / 'policy_parameters.json', monitor.control.snapshot())
    measured_usage = usage()
    raw_path = out / 'captured/lats.bin'
    latency = np.fromfile(raw_path, dtype=np.uint64) if raw_path.exists() else np.array([], dtype=np.uint64)
    rows = latency.reshape(-1, 3) if len(latency) % 3 == 0 else np.empty((0, 3))
    active = [row for row in frames if row['kind'] == 'main' and row['eligible_roi'] and not row['suppress_detector']]
    coverage = sum(row['interval_seconds'] for row in active if row['valid']) / sum(row['interval_seconds'] for row in active) if active else None
    checks = {'no_runtime_failure': failure is None, 'restored': restoration['passed'] and not cleanup_errors,
              'reporter_coverage': reports is not None and reports.error is None and len(reports.rows) >= case['end_seconds'] // 2,
              'request_count': len(rows) > 0 and abs(len(rows) - case['expected_requests']) <= 9,
              'latency_clock': len(rows) > 0 and exited is not None and float(rows[:, 2].max()) / 1e9 <= exited + 1,
              'valid_monitor_coverage': monitor.off or coverage is not None and coverage >= .9,
              'all_events': driver is not None and len(driver.events) == len(case['events'])}
    result = {'case': case, 'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks,
              'failure': failure, 'requests': len(rows), 'ROI_seconds': roi, 'LC_exit_seconds': exited,
              'pooled_p99_ms': float(np.percentile(rows[:, 2], 99)) / 1e6 if len(rows) else None,
              'monitor_valid_fraction': coverage, 'RF_calls': len(rf_results), 'actions': actions,
              'report_count': len(reports.rows) if reports else 0, 'reporter_error': reports.error if reports else 'not_started',
              'initial_usage': initial_usage, 'final_usage': measured_usage, 'algorithm_CPU_seconds': algorithm_cpu,
              'RF_inference_CPU_seconds': inference_cpu, 'latency_scope': 'all_harness_measurement_requests'}
    save(out / 'summary.json', result)
    return result
