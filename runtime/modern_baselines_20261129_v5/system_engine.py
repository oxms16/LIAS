"""One owned trial: detection, productive BE control, or fixed-resource monitoring."""
import json
try:
    import resource
except ImportError:
    resource=None
import subprocess
import time
import uuid
import traceback
from pathlib import Path
import numpy as np
from common import HERE, command, read, save
from backend import Application, NativeBE, PerfSession, Reports, Resources
from policy import Monitor
from sampling import complete_pair, counter_rates
from baseline_policy import Baseline
from pressure import Pressure
from modern_policy import ModernPolicy
from telemetry import Telemetry,TelemetryUnavailable
from telemetry_mapping import map_orchid
from process_lifecycle import confirmed_normal_lc_exit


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
                elif event['kind'] == 'pressure_start':
                    self.be.start(event['pressure'])
                elif event['kind'] == 'pressure_stop':
                    self.be.stop(event['pressure'])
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
    if resource is None:return {'platform':'offline_non_Linux','CPU_unavailable':True}
    own, children = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return {'runner_user_seconds': own.ru_utime, 'runner_system_seconds': own.ru_stime,
            'children_user_seconds': children.ru_utime, 'children_system_seconds': children.ru_stime,
            'runner_peak_rss_bytes': own.ru_maxrss * 1024}


def run_case(out, matrix_case, spec, tau, identity):
    # Keep the raw prefix; exclude the common, fixed preparation request count.
    case = dict(matrix_case)
    prefix = matrix_case.get('precondition_seconds', 120)
    case['precondition_seconds'] = prefix
    expected = case['expected_measurement_requests']
    low = case['qps_trace'][0][1]
    case.update(stage='E' if case['method']=='Lias' else 'F',
                variant='joint' if case['method']=='Lias' else 'off', BE=None,
                expected_requests=expected+prefix*low,
                end_seconds=prefix+case['measurement_seconds'],
                deadline_seconds=prefix+case['measurement_seconds']+300)
    case['qps_trace'] = [[0,low]]+[[prefix+t,q] for t,q in matrix_case['qps_trace'][1:]]
    case['events'] = [{'kind':'qps','seconds':t,'qps':q} for t,q in case['qps_trace'][1:]]
    for event in case['pressure_events']:
        case['events'] += [dict(kind='pressure_start', pressure=event['kind'], seconds=prefix+event['start_seconds']),
                           dict(kind='pressure_stop', pressure=event['kind'], seconds=prefix+event['stop_seconds'])]
    case['events'].sort(key=lambda x:x['seconds'])
    modern_name=case['method'] if case['method'] in ('OSML+','Orchid') else None
    reference=case['method']=='reference'
    baseline = Baseline(case['method'],case['seed']) if case['method'] in ('PARTIES','CLITE','OLPart') else None
    modern=ModernPolicy(modern_name,case['seed'],case.get('mb_per_way')) if modern_name else None
    last_baseline_id, baseline_reports = -1, 0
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
        'RF0_fallback': False, 'in_run_reclaim': baseline is not None,
        'monitor_events': monitor.events if not monitor.off else [],
        'F_CPU_scope': 'runner_and_reaped_cli_perf_children_including_common_harness; report_off_and_paired_differences',
        'latency_P99_scope': 'measurement_requests_after_fixed_low_qps_precondition_prefix;15s_harness_warmup_also_excluded',
        'precondition_seconds': prefix,
        'baseline_identity': 'single_LC_CPU_LLC_adapters_from_legacy_sources_with_recorded_repairs' if baseline else None})
    save(out / 'source_identity.json', identity)
    origin = time.monotonic()
    save(out / 'time_origin.json', {'monotonic_seconds': origin})
    elapsed = lambda: time.monotonic() - origin
    allocation = reports = driver = process = main = pid = be = None
    sessions, frames, actions, decisions, rf_results, gaps = [], [], [], [], [], []
    failure, cleanup_errors = None, []
    interval, pair = 1000, None
    precondition_gate = None
    telemetry=None;neighbor_set=None;telemetry_started=None;last_telemetry=None;last_modern_decision=-1e9
    last_modern_action=-1e9;modern_records=[]
    isolated=case.get('isolated_reference',{})
    algorithm_cpu = inference_cpu = 0.
    roi = exited = None
    trace = (out / 'frames.jsonl').open('w')

    def new_session(kind, events, sample_ms=1000):
        session = PerfSession(out, len(sessions), kind, events, pid, origin, sample_ms)
        sessions.append(session)
        return session

    def record(row, suppress=False):
        nonlocal pair, algorithm_cpu, roi, precondition_gate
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
            if precondition_gate is None and row['end_seconds'] >= roi + prefix:
                precondition_gate = {'seconds':row['end_seconds'],
                    'signals':observation.get('signals',{}),
                    'auxiliary':observation.get('source_detectors',{}).get('stall2_per_instruction',{}),
                    'initial_allocation':[allocation.cores,allocation.ways]}
                save(out / 'precondition_gate.json',precondition_gate)
                if not observation.get('signals',{}).get('ucl_ready'):
                    raise RuntimeError('Lias UCL not ready at fixed common preparation boundary')
                if not precondition_gate['auxiliary'].get('ready'):
                    raise RuntimeError('Auxiliary A not ready at fixed common preparation boundary')
            ticket = observation.get('joint', {}).get('ticket')
            if row['end_seconds'] < roi + prefix:
                if ticket and monitor.control:
                    monitor.control.pending = None
                ticket = None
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
        be = Pressure(owner,out,origin)
        be.prepare()
        allocation.apply(spec['cores'], spec['ways'], None)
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
            if modern is not None or reference:
                telemetry=Telemetry(pid,list(range(spec['cores'])),[],out,origin)
                telemetry.start();telemetry_started=elapsed()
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
                            readback = allocation.apply(plan['to_cores'], plan['to_ways'], None)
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
                if be:
                    be.check()
                if telemetry is not None and roi is not None:
                    try:
                        with be.lock:
                            kinds=sorted(be.active)
                            neighbors=sorted(s.pid for s in be.ipc if s.kind in kinds and not s.stopped)
                            if neighbors!=neighbor_set:
                                telemetry.update_neighbors(neighbors);neighbor_set=neighbors;telemetry_started=elapsed()
                            neighbor_cores=3 if kinds==['cpu'] else 4 if kinds else 0
                            neighbor_ways=8 if kinds==['cache'] else 20-allocation.ways if kinds else 0
                            snapshot=telemetry.snapshot(allocation.cores,allocation.ways,neighbor_cores,neighbor_ways,case['mb_per_way'])
                    except TelemetryUnavailable:
                        if elapsed()-telemetry_started>5:raise
                        snapshot=None
                    except Exception as telemetry_error:
                        receipt=confirmed_normal_lc_exit(telemetry_error,pid,process)
                        if receipt is not None:
                            receipt['observed_seconds']=elapsed()
                            with (out/'LC_lifecycle.jsonl').open('a') as handle:handle.write(json.dumps(receipt)+'\n')
                            break
                        raise
                    if snapshot is not None and snapshot['sample_id']!=last_telemetry:
                        last_telemetry=snapshot['sample_id']
                        with (out/'modern_telemetry.jsonl').open('a') as handle:handle.write(json.dumps(snapshot)+'\n')
                        report=reports.latest(snapshot['observed_seconds'])
                        gap=.1 if modern_name=='OSML+' else 1.
                        if modern is not None and elapsed()>=roi+prefix and report is not None and elapsed()-last_modern_decision>=gap and snapshot['observed_seconds']>last_modern_action+.15:
                            if elapsed()-report['observed_seconds']>1.5:raise RuntimeError('Modern policy latency report stale')
                            data=dict(cores=allocation.cores,ways=allocation.ways,p99_ms=report['p99_ms'],report_id=report['id'],
                                sample_id=snapshot['sample_id'],provenance='actual_owned_pqos_and_proc',osml_features=snapshot['features'])
                            if modern_name=='Orchid':
                                current_qps=next(q for t,q in reversed(case['qps_trace']) if elapsed()-roi>=t)
                                refs=[isolated[f"LC:{case['application']}:{current_qps}"]]
                                if kinds:refs.append(isolated['BE:'+kinds[0]])
                                data.update(map_orchid(snapshot,refs))
                            started=elapsed();target=modern.observe(data);last_modern_decision=elapsed()
                            modern_records.append(dict(input=data,decision=target,observed_seconds=started))
                            decision=dict(target,report_id=report['id'],resolved_seconds=elapsed())
                            decisions.append(decision)
                            cores,ways=target['target_cores'],target['target_ways']
                            if (cores,ways)!=(allocation.cores,allocation.ways):
                                before=elapsed();readback=allocation.apply(cores,ways,None)
                                last_modern_action=elapsed()
                                actions.append(dict(decision,start_seconds=before,verified_seconds=last_modern_action,
                                    verified=True,to_cores=cores,to_ways=ways,readback=readback))
                if baseline and roi is not None:
                    fresh = [r for r in reports.rows if r['id']>last_baseline_id]
                    for report in fresh:
                        last_baseline_id=report['id']
                        if report['published_seconds'] < roi+prefix: continue
                        baseline_reports += 1
                        if baseline_reports % 5: continue
                        if elapsed()-report['observed_seconds']>1.5:
                            raise RuntimeError('Baseline periodic feedback stale at decision')
                        target=baseline.observe(report['p99_ms'],allocation.cores,allocation.ways)
                        before=elapsed()
                        decision=dict(target,report_id=report['id'],report_observed_seconds=report['observed_seconds'],
                                      resolved_seconds=before)
                        decisions.append(decision)
                        cores,ways=target['target_cores'],target['target_ways']
                        if (cores,ways)!=(allocation.cores,allocation.ways):
                            readback=allocation.apply(cores,ways,None)
                            actions.append(dict(decision,start_seconds=before,verified_seconds=elapsed(),
                                                verified=True,to_cores=cores,to_ways=ways,readback=readback))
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
    except BaseException as exc:
        failure = {'type': type(exc).__name__, 'message': str(exc), 'censored_at_deadline': isinstance(exc, TimeoutError),
                   'command': getattr(exc, 'cmd', None), 'stderr': getattr(exc, 'stderr', None),
                   'traceback':traceback.format_exc(),'observed_seconds':elapsed(),
                   'process_context':exc.record() if hasattr(exc,'record') else None}
        (out/'failure_traceback.txt').write_text(failure['traceback'])
    finally:
        if telemetry is not None:
            try:telemetry.stop()
            except Exception as exc:cleanup_errors.append('modern_telemetry: '+repr(exc))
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
        save(out/'modern_decisions.json',modern_records)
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
    measurement_rows = rows[prefix*low:]
    checks['measurement_request_count'] = abs(len(measurement_rows)-expected)<=9
    checks['precondition_readiness'] = case['method']!='Lias' or precondition_gate is not None and precondition_gate['signals'].get('ucl_ready',False)
    checks['modern_decisions'] = modern is None or len(modern_records)>0
    result = {'case': case, 'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks,
              'failure': failure, 'requests': len(rows), 'ROI_seconds': roi, 'LC_exit_seconds': exited,
              'pooled_p99_ms': float(np.percentile(measurement_rows[:, 2], 99)) / 1e6 if len(measurement_rows) else None,
              'measurement_requests':len(measurement_rows), 'precondition_requests':prefix*low,
              'measurement_origin_seconds':roi+prefix if roi is not None else None,
              'monitor_valid_fraction': coverage, 'RF_calls': len(rf_results), 'actions': actions,
              'report_count': len(reports.rows) if reports else 0, 'reporter_error': reports.error if reports else 'not_started',
              'initial_usage': initial_usage, 'final_usage': measured_usage, 'algorithm_CPU_seconds': algorithm_cpu,
              'RF_inference_CPU_seconds': inference_cpu, 'latency_scope': 'measurement_requests_after_fixed_prefix'}
    save(out / 'summary.json', result)
    return result
