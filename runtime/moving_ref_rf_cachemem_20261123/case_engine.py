"""Actual counter-triggered bounded A/B/C/I runs, independent input thread."""
import argparse
import contextlib
import fcntl
import json
import math
import pickle
import random
import subprocess
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
import numpy as np
from support import APP_NAME,META,HERE, ROOT, PREP, OLD, MODEL, RF_FEATURES, IMAGE, command, inspect, save, sha, protocol, identities, load_base, asset_check, Signals
from controller import Joint
from detectors import Bank
from actor import OwnedActor
from pressure import Injection
from driver import Driver
from rf_inference import FrozenRF
from monitoring import IMC,Sampler,evidence
from atomic_io import set_qps
from clock_guard import inspect_latencies
from runtime import Session, Reporter
from sampling import complete_pair, counter_rates


def run_case(root,case,p,tau,base,frozen):
    out=root/case['id'];out.mkdir();(out/'captured').mkdir();backup=out/'original_app_files';backup.mkdir()
    assert case['mode'] in ['B','I','C'] and case['stage'] in ['closedloop','physics']
    physical=case['stage']=='physics'
    assert case['observer']==physical and not case['with_be']
    save(out/'case.json',case)
    save(out/'effective_protocol.json',p)
    original=base.snapshot(APP_NAME);cat=command(['sudo','-n','pqos','--iface=os','-s'])
    if original['cpuset']!='0-2' or original['memory_limit']!=16*1024**3 or original['cpu_quota']!=0 or base.app_pids(APP_NAME):
        raise RuntimeError('Unexpected or busy initial Img-dnn')
    if inspect(APP_NAME)['HostConfig']['CpusetMems']!='0':raise RuntimeError('Unexpected initial NUMA')
    donors={n:inspect(n) for n in ['FM','SC']}
    for n in [x for x in ['FM','SC','xapian','moses','img-dnn'] if x!=APP_NAME]:
        top=command(['docker','top',n,'-eo','pid,comm'])
        if any(x in top for x in ['freqmine','streamcluster','xapian_integrat','img-dnn_integrat']):raise RuntimeError('Other benchmark active')
    for name in base.FILES:command(['docker','cp',APP_NAME+':'+base.APP+'/'+name,str(backup/name)])
    model=FrozenRF(HERE/'models'/APP_NAME/'rf_arrays.npz')
    assert sha(MODEL)==META['model_sha256']
    owner=uuid.uuid4().hex;be='lias-typed-'+owner[:16]
    actor=OwnedActor(base,be,owner,cat,case,p,out)
    expected=case['expected_requests']
    save(out/'budget.json',{'expected_requests':expected,'tau':tau,'tau_role':'old temporary preflight threshold' if case['id'].startswith('pre_') else 'independent calibration/evaluation'})
    (out/'cat_original.txt').write_text(cat)
    save(out/'manifest.json',{'source_identities':frozen,'owner':owner,'BE_container':be,'original':original,
          'original_file_sha256':{n:sha(backup/n) for n in base.FILES},'RF_features_order':RF_FEATURES})
    signal=Signals(p['eie_features'],p['iie_features'],p['baseline_frames'],p['ucl_window'],p['alpha'],p['ucl_L'])
    control=Joint(p,tau,Bank(p,tau),case['mode'],seed=case['seed'])
    events=list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
    app=pid=main=None;created=False;driver=reporter=None;roi=exited=None;ucl_ready=None
    failure=None;errors=[];frames=[];reports=[];sessions=[];decisions=[];actions=[];gaps=[];be_final=None
    start=time.monotonic();elapsed=lambda:time.monotonic()-start
    main_interval_ms=1000;pair_first=None
    heartbeat=0.;last_be_check=0.;be_live=False;rf_results=[];be_observations=[]
    injection=Injection(case,p,out,start);imc=sampler=None;imc_rows=[];worker_rows=[];pressure_cleanup=None;technical_done=False;diagnostic_index=0
    trace=(out/'frames.jsonl').open('w')
    journal=(out/'decisions.jsonl').open('w')

    def parse_report_clock(payload):
        report=base.parse_report(payload)
        if report['p99_ms']<0 or report['p99_ms']>(elapsed()+1.)*1000:
            save(out/'report_clock_failure.json',dict(payload=payload,report=report,elapsed_seconds=elapsed()))
            raise RuntimeError('Measured latency exceeds elapsed run time')
        return report

    def record_frames(rows, suppress=False):
        nonlocal ucl_ready,pair_first
        actionable=[]
        for f in rows:
            f['stream_frame_id']=len(frames)
            f['observed_seconds']=elapsed()
            f['eligible_roi']=roi is not None and f['begin_seconds']>=roi+1
            f['suppress_detector']=suppress
            if f['kind']=='main' and f['eligible_roi'] and not suppress:
                if main_interval_ms==500:
                    half=signal.half_second_iie(f)
                    f['half_iie']=half
                    policy=control.s3.observe(f,half,signal.baseline)
                    f['half_policy']=policy
                    if pair_first is not None and complete_pair(pair_first,f):
                        rates=counter_rates([pair_first,f],events)
                        combined=dict(f,begin_seconds=pair_first['begin_seconds'],
                                      interval_seconds=pair_first['interval_seconds']+f['interval_seconds'],
                                      rates=rates or {},valid=rates is not None)
                        report=next((r for r in reversed(reporter.snapshot())
                                     if r['observed_seconds']<=combined['end_seconds']),None)
                        obs=signal.update(combined,report,10)
                        f['paired_frame_id']=pair_first['stream_frame_id']
                        pair_first=None
                        if not physical:
                            f['controller_reset_serial']=control.reset_serial
                            f['source_detectors'],f['iie_observer'],f['joint']=control.observe(
                                combined,obs,signal.baseline,actor.cores,actor.ways,policy_override=policy)
                            ticket=f['joint']['ticket']
                            if ticket is not None:actionable.append((f,ticket))
                    else:
                        pair_first=f if f['valid'] and f['full_interval'] else None
                else:
                    report=next((r for r in reversed(reporter.snapshot())
                                 if r['observed_seconds']<=f['end_seconds']),None)
                    obs=signal.update(f,report,10)
                    if not physical:
                        f['controller_reset_serial']=control.reset_serial
                        f['source_detectors'],f['iie_observer'],f['joint']=control.observe(
                            f,obs,signal.baseline,actor.cores,actor.ways)
                        ticket=f['joint']['ticket']
                        if ticket is not None:actionable.append((f,ticket))
                if 'obs' in locals():
                    f['signals']=obs
                    if obs.get('ucl_ready') and ucl_ready is None:ucl_ready=f['end_seconds']
                    del obs
            frames.append(f);trace.write(json.dumps(f)+'\n');trace.flush()
        return actionable

    def new_main():
        session=Session(out,'main',sum(s.kind=='main' for s in sessions),events,pid,start,p,main_interval_ms)
        sessions.append(session);return session

    def fresh_rf(ticket):
        nonlocal main
        gap={'start_seconds':elapsed(),'ticket_id':ticket['id']}
        record_frames(main.stop(),suppress=True);main=None;control.gap()
        rf=Session(out,'rf',sum(s.kind=='rf' for s in sessions),RF_FEATURES,pid,start,p);sessions.append(rf)
        selected=None;seen=[]
        try:
            # Observer qualification retains an eight-interval RF segment at
            # each diagnostic point. Actual B/I/C calls still use one interval.
            required_intervals=case.get('diagnostic_intervals',1) if physical else 1
            deadline=time.monotonic()+p['rf_deadline_seconds']+required_intervals-1
            while time.monotonic()<deadline:
                rows=rf.poll();record_frames(rows,suppress=True);seen+=rows
                full=[f for f in rows if f['full_interval']]
                if any(not f['valid'] for f in full):raise RuntimeError('Fresh RF full interval failed runtime/PMU gate')
                if len([f for f in seen if f['full_interval']])>=required_intervals:
                    selected=full[-1];break
                if app.poll() is not None:break
                if rf.process.poll() is not None:raise RuntimeError('RF collector exited before full observation')
                time.sleep(.04)
        finally:
            tail=rf.stop();record_frames(tail,suppress=True);seen+=tail
            gap['end_seconds']=elapsed();gap['seconds']=gap['end_seconds']-gap['start_seconds']
            gaps.append(gap)
        if selected is None:
            if app.poll() is not None:
                gap['normal_application_end_censored']=app.returncode==0
                return None
            raise RuntimeError('No fresh RF full interval within deadline')
        vector=[round(selected['events'][event]['count']) for event in RF_FEATURES]
        pred,decision,votes=model.infer([vector]);prediction=int(pred[0])
        result={'prediction':prediction,'probabilities':decision[0].tolist(),'votes':votes[0].tolist(),'model':'frozen_application_RF','model_sha256':sha(MODEL),'input_vector':vector,'features':RF_FEATURES,
                'sample_begin_seconds':selected['begin_seconds'],'sample_end_seconds':selected['end_seconds'],
                'returned_seconds':elapsed(),'folder':str(rf.out),'ticket_id':ticket['id']}
        result['allocation']={'cores':actor.cores,'ways':actor.ways}
        save(rf.out/'prediction.json',result);rf_results.append(result);save(out/'RF_results.json',rf_results)
        if app.poll() is None:main=new_main()
        return result

    try:
        actor.prepare();created=True
        injection.prepare();imc=IMC(out,start,p)
        save(out/'initial_allocation.json',actor.apply(p['initial_cores'],p['initial_ways']))
        save(out/'initial_readback.json',actor.readback())
        base.prepare_config();set_qps(command,base.APP,p['low_qps'])
        launch=base.launch(p,case,expected)
        save(out/'LC_launch.json',launch)
        with (out/'application.log').open('w') as log:
            app=subprocess.Popen(launch,stdout=log,stderr=subprocess.STDOUT)
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                matches=base.app_pids(APP_NAME)
                if len(matches)==1:pid=matches[0];break
                if app.poll() is not None:raise RuntimeError('Application exited during startup')
                time.sleep(.1)
            if pid is None:raise RuntimeError('No unique application PID')
            # Img-dnn loads models before creating its worker pool. Attaching
            # inheritable PMU events during that interval can fail clone().
            worker_deadline=time.monotonic()+40;required_threads=p["threads"] if APP_NAME=="xapian" else p["threads"]+1
            while len(list(Path(f'/proc/{pid}/task').glob('*')))<required_threads:
                if app.poll() is not None:raise RuntimeError('Img-dnn exited before worker pool readiness')
                if time.monotonic()>worker_deadline:raise TimeoutError('Img-dnn worker pool did not initialize')
                time.sleep(.05)
            save(out/'worker_pool_ready.json',dict(pid=pid,threads=len(list(Path(f'/proc/{pid}/task').glob('*'))),
                required_threads=required_threads,observed_seconds=elapsed(),before_main_PMU=True))
            main=new_main();driver=Driver(case,p,injection,start,out,base.APP);driver.thread.start()
            sampler=Sampler(pid,injection,start,out);sampler.thread.start()
            reporter=Reporter(base.APP,(backup/'latency_of_last_second.txt').read_text(),parse_report_clock,start,out,driver.set_roi)
            reporter.thread.start()
            while app.poll() is None:
                if elapsed()>p['case_deadline_seconds']:raise TimeoutError('Retained censored/incomplete run: case deadline')
                if driver.error:raise RuntimeError('Input driver: '+driver.error)
                if reporter.error:raise RuntimeError('Independent reporter: '+reporter.error)
                if main is None:break
                if main.process.poll() is not None and app.poll() is None:
                    if pid not in base.app_pids(APP_NAME):
                        app.wait(timeout=5);break
                    raise RuntimeError('Main collector stopped while LC active')
                roi=reporter.roi_value()
                # Process at most one physical interval before allowing a synchronous RF switch.
                rows=main.poll()
                for pos,f in enumerate(rows):
                    tickets=record_frames([f])
                    if not tickets:continue
                    frame,ticket=tickets[0];rf_result=None
                    if ticket['needs_rf']:
                        if pos+1<len(rows):record_frames(rows[pos+1:],suppress=True)
                        rf_result=fresh_rf(ticket)
                        if rf_result is None:
                            cancelled={**ticket,'cancelled_at_application_end':True}
                            decisions.append(cancelled);journal.write(json.dumps(cancelled)+'\n');journal.flush()
                            control.pending=None;break
                    plan=control.resolve(ticket,rf_result['prediction'] if rf_result else None)
                    plan.update({'trigger_end_seconds':frame['end_seconds'],'resolved_seconds':elapsed(),'RF':rf_result,'observer_only':case['observer']})
                    decisions.append(plan);journal.write(json.dumps(plan)+'\n');journal.flush()
                    action=None
                    if plan['changes_resources'] and not case['observer'] and app.poll() is None:
                        before=elapsed();applied=actor.apply(plan['to_cores'],plan['to_ways'])
                        action={**plan,'start_seconds':before,'verified_seconds':elapsed(),'verified':True,**applied}
                        actions.append(action);save(out/'actions.json',actions)
                        save(out/f'action_{len(actions):02d}_readback.json',actor.readback())
                        print(json.dumps({'case':case['id'],'action':len(actions),'EIE':plan['eie_branch'],'IIE':plan['iie_branch'],
                          'RF':rf_result['prediction'] if rf_result else None,'cores':actor.cores,'ways':actor.ways}),flush=True)
                    control.finish(plan,action)
                    if action is not None:
                        signal.intervened(action['verified_seconds'])
                        if case['mode'] in ['I','C'] and main is not None:
                            record_frames(main.stop(),suppress=True)
                            main_interval_ms=500;pair_first=None;main=new_main()
                    save(out/'policy_parameters.json',control.snapshot())
                    if ticket['needs_rf']:break
                if main is not None and main_interval_ms==500 and control.s3.epoch is not None and len(control.s3.epoch['fit'])>=10:
                    record_frames(main.stop(),suppress=True)
                    main_interval_ms=1000;pair_first=None;control.gap();main=new_main()
                injection.check_alive()
                if sampler.error:raise RuntimeError('Resource sampler: '+sampler.error)
                if imc.process.poll() is not None:raise RuntimeError('IMC collector stopped early')
                if physical and roi is not None and diagnostic_index<len(case.get('diagnostic_rf_times',[])):
                    due=case['diagnostic_rf_times'][diagnostic_index]
                    if elapsed()-roi>=due:
                        fresh_rf(dict(id='diagnostic_'+str(diagnostic_index+1),role='qualification_only'))
                        diagnostic_index+=1
                if physical and case['technical_probe'] and not technical_done and roi is not None and elapsed()-roi>=p['source_spec']['smoke_resource_probe_seconds']:
                    assert injection.active and actor.cores==3 and actor.ways==8
                    before=elapsed();applied=actor.apply(6,12)
                    action=dict(id=1,action_role='technical_resource_qualification',from_cores=3,to_cores=6,from_ways=8,to_ways=12,
                        start_seconds=before,verified_seconds=elapsed(),verified=True,**applied)
                    actions.append(action);save(out/'actions.json',actions);save(out/'action_01_readback.json',actor.readback());technical_done=True
                    print(json.dumps({'case':case['id'],'technical_resource_probe':True,'cores':6,'ways':12}),flush=True)
                if case['with_be'] and elapsed()-last_be_check>=1:
                    state=actor.observe(elapsed());be_live=be_live or state['Running'];last_be_check=elapsed()
                    be_observations.append(dict(observed_seconds=elapsed(),state=state));save(out/'BE_observations.json',be_observations)
                if elapsed()-heartbeat>=10:
                    save(root/'progress.json',{'running':case['id'],'elapsed_seconds':elapsed(),'roi_seconds':roi,'actions':len(actions),
                           'RF_calls':sum(s.kind=='rf' for s in sessions),'cores':actor.cores,'ways':actor.ways,'ordinal':case['ordinal'],'planned':case['planned']})
                    heartbeat=elapsed()
                time.sleep(.1)
            exited=elapsed()
            if main is not None:record_frames(main.stop(),suppress=True)
            if app.poll() is None:app.wait(timeout=5)
            if app.returncode!=0:raise RuntimeError('Nonzero LC exit')
            driver.stop()
            reporter.stop()
            if driver.error:raise RuntimeError('Input driver failed: '+driver.error)
            if reporter.error:raise RuntimeError('Independent reporter failed: '+reporter.error)
        if injection.active:injection.stop(planned=True)
        if case['with_be']:
            starts=[e for e in driver.snapshot() if e['kind']=='BE']
            if not starts:raise RuntimeError('Planned BE never started')
            while True:
                state=actor.observe(elapsed())
                if state['Status']=='exited':be_final=state;break
                if elapsed()>p['case_deadline_seconds'] or elapsed()-starts[0]['observed_seconds']>p['be_deadline_seconds']:
                    raise TimeoutError('Retained censored/incomplete BE drain at deadline')
                time.sleep(.3)
    except BaseException as exc:
        failure={'type':type(exc).__name__,'message':str(exc),'stderr':getattr(exc,'stderr',None),
                 'censored_at_deadline':isinstance(exc,TimeoutError)}
    finally:
        if driver:
            try:driver.stop()
            except BaseException as exc:errors.append('driver_stop:'+str(exc))
        if reporter:
            try:reporter.stop()
            except BaseException as exc:errors.append('reporter_stop:'+str(exc))
        if sampler:
            try:sampler.stop()
            except BaseException as exc:errors.append('sampler_stop:'+str(exc))
        if imc:
            try:imc_rows=imc.stop();save(out/'imc_frames.json',imc_rows);save(out/'imc_session.json',imc.record())
            except BaseException as exc:errors.append('IMC_stop:'+str(exc))
        if injection.worker:
            try:worker_rows=injection.worker.stop();save(out/'worker_frames.json',worker_rows);save(out/'worker_session.json',injection.worker.record())
            except BaseException as exc:errors.append('worker_stop:'+str(exc))
        else:save(out/'worker_frames.json',[])
        try:pressure_cleanup=injection.finish();save(out/'pressure_cleanup.json',pressure_cleanup)
        except BaseException as exc:errors.append('pressure_cleanup:'+str(exc))
        try:actor.cleanup()
        except BaseException as exc:errors.append('BE_cleanup:'+str(exc))
        try:
            if pid is None and app is not None and app.poll() is None:
                owned=base.owned_app_pids(case,expected,p)
                if len(owned)==1:pid=owned[0]
            if pid is not None and pid in base.app_pids(APP_NAME):
                command(['sudo','-n','kill','-TERM',str(pid)])
                try:app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in base.app_pids(APP_NAME):command(['sudo','-n','kill','-KILL',str(pid)])
                    app.wait(timeout=5)
        except BaseException as exc:errors.append('LC_cleanup:'+str(exc))
        for session in sessions:
            try:record_frames(session.stop(),suppress=True)
            except BaseException as exc:errors.append('perf_cleanup:'+str(exc))
        for name in base.FILES:
            try:command(['docker','cp',APP_NAME+':'+base.APP+'/'+name,str(out/'captured'/name)])
            except BaseException as exc:errors.append('capture:'+name+':'+str(exc))
        for name in base.FILES:
            try:command(['docker','cp',str(backup/name),APP_NAME+':'+base.APP+'/'+name])
            except BaseException as exc:errors.append('restore:'+name+':'+str(exc))
        errors+=actor.restore(original['cpuset'])
        trace.close();journal.close()
    policy_parameters=control.snapshot();save(out/'policy_parameters.json',policy_parameters)
    save(out/'RF_results.json',rf_results)
    driver_events=driver.snapshot() if driver else []
    reports=reporter.snapshot() if reporter else []
    report_stats=reporter.record() if reporter else None
    save(out/'reporter_stats.json',report_stats)
    save(out/'driver_events.json',driver_events);save(out/'reports.json',reports);save(out/'actions.json',actions)
    save(out/'RF_gaps.json',gaps);save(out/'sessions.json',[s.record() for s in sessions])
    restored={'files':{n:command(['docker','exec',APP_NAME,'sha256sum',base.APP+'/'+n]).split()[0]==sha(backup/n) for n in base.FILES},
      'LC_resources':base.snapshot(APP_NAME)==original,'CAT':command(['sudo','-n','pqos','--iface=os','-s'])==cat,
      'donors':all(inspect(n)==d for n,d in donors.items()),'no_LC_process':not base.app_pids(APP_NAME),
      'no_owned_BE':not command(['docker','ps','-aq','--filter','label=lias.core_control='+owner]).strip(),
      'source_identity':identities()==frozen,'pressure_container_removed':bool(pressure_cleanup and pressure_cleanup['restored'])}
    restore_ok=all(restored['files'].values()) and all(v for k,v in restored.items() if k!='files')
    binary=out/'captured/lats.bin';raw=np.fromfile(binary,dtype=np.uint64) if binary.exists() else np.array([],dtype=np.uint64)
    fresh=bool(raw.size) and raw.size%3==0 and sha(binary)!=sha(backup/'lats.bin')
    values=raw.reshape(-1,3)/1e6 if fresh else np.zeros((0,3))
    active=[f for f in frames if f['kind']=='main' and f['eligible_roi'] and f['full_interval'] and exited is not None and f['end_seconds']<=exited]
    valid=[f for f in active if f['valid']]
    expected_observation_seconds=0.
    for s in sessions:
        if s.kind!='main' or roi is None or exited is None or s.stop_requested is None:continue
        offset=max(0.,roi+1-(s.started-start))
        last=min(s.stop_requested-start,exited)-(s.started-start)
        expected_observation_seconds+=max(0.,last-offset)
    active_coverage=min(1.,sum(f['interval_seconds'] for f in valid)/max(1.,expected_observation_seconds))
    full_fraction=len(valid)/len(active) if active else 0.
    switch=next((e['observed_seconds'] for e in driver_events if e['kind']=='qps'),None)
    high_reports=[r for r in reports if switch is not None and r['observed_seconds']>=switch+p['phase_guard_seconds']]
    high_iie=[f['signals']['iie'] for f in valid if f.get('signals',{}).get('state')=='observed' and switch is not None and f['begin_seconds']>=switch+p['phase_guard_seconds']]
    be_event=next((e for e in driver_events if e['kind']=='BE'),None)
    planned_times=[e['start_seconds'] for e in driver_events]
    completed_rf=rf_results
    driver_timing=all(e['start_seconds']-e['roi_seconds']-e['scheduled_roi_seconds']<=p['maximum_driver_start_lateness_seconds'] for e in driver_events)
    clock=inspect_latencies(raw.reshape(-1,3) if fresh else np.zeros((0,3),dtype=np.uint64),exited if exited is not None else elapsed(),reports)
    save(out/'clock_integrity.json',clock)
    checks={'clock_integrity':clock['passed'],'driver_completed':failure is None and driver is not None and not driver.error,
      'LC_exit0':app is not None and app.returncode==0,'fresh_binary':fresh,'count_within9':abs(len(values)-expected)<=9,
      'active_monitor_coverage':active_coverage>=p['minimum_active_monitor_coverage'] and full_fraction>=p['minimum_active_monitor_coverage'],
      'perf_exit_status':bool(sessions) and all(s.process.returncode in [0,130,-2] for s in sessions),
      'driver_events':switch is not None and (not case['with_be'] or be_event is not None),
      'driver_start_lateness_at_most1s':driver_timing,
      'independent_reporter_coverage':report_stats is not None and report_stats['error'] is None and report_stats['maximum_poll_gap_seconds']<=p['maximum_report_poll_gap_seconds'],
      'baseline_UCL_before_inputs':bool(planned_times) and ucl_ready is not None and ucl_ready<min(planned_times),
      'enough_high_reports':len(high_reports)>=case['high_seconds']//2,
      'enough_calibration_IIE_samples':not physical or len(high_iie)>=20,
      'all_scheduled_inputs_acknowledged':len(driver_events)==len(case['events']),
      'BE_normal_completion':not case['with_be'] or be_final is not None and be_final['ExitCode']==0 and not be_final['OOMKilled'],
      'native_BE_live_evidence':not case['with_be'] or actor.seen_live,
      'only_counter_RF':all(d['action_role']=='counter_triggered' and d['needs_rf'] and d['eie_branch'] for d in decisions if d.get('RF') is not None),
      'physical_no_counter_decisions':not physical or not decisions,
      'pressure_lifecycle':case['external']=='none' or bool(pressure_cleanup and pressure_cleanup['started'] and pressure_cleanup['planned_stop'] and pressure_cleanup['live_before_our_stop'] and not pressure_cleanup['oom_killed']),
      'independent_IMC':len([f for f in imc_rows if f['valid']])>=min(60,case['nominal_roi_seconds']//2) and all(f['valid'] for f in imc_rows[:-1]),
      'technical_probe_performed':not case['technical_probe'] or technical_done,
      'no_cleanup_errors':not errors,'restored':restore_ok}
    result={'clock_integrity':clock,'policy_parameters':policy_parameters,'RF_predictions':rf_results,
      'RF_attempts':sum(s.kind=='rf' for s in sessions),'RF_censored_attempts':sum(bool(d.get('cancelled_at_application_end')) for d in decisions),
      'allocation_role':'productive_fixed_work_FM' if case['with_be'] else 'idle_allocation_witness',
      'BE_live_observed':actor.seen_live,'case':case,'status':'passed' if all(checks.values()) else 'failed','checks':checks,'failure':failure,'cleanup_errors':errors,
      'restoration':restored,'expected_requests':expected,'requests':len(values),'exact_count_match':len(values)==expected,
      'latency_sha256':sha(binary) if binary.exists() else None,'roi_seconds':roi,'LC_exit_seconds':exited,'qps_write_seconds':switch,
      'UCL_ready_seconds':ucl_ready,'baseline':signal.baseline,'zero_reference_features':[k for k,v in (signal.baseline or {}).items() if v==0],
      'report_count':len(reports),'high_report_count':len(high_reports),'reporter_stats':report_stats,'high_iie_values':high_iie,'tau':tau,
      'pooled_p99_ms':float(np.percentile(values[:,2],99)) if len(values) else None,
      'active_full_frames':len(active),'valid_main_frames':len(valid),'expected_observation_seconds':expected_observation_seconds,'active_monitor_coverage':active_coverage,
      'whole_ROI_valid_observed_seconds':sum(f['interval_seconds'] for f in valid),
      'whole_ROI_detector_processed_seconds':sum(f['interval_seconds'] for f in valid if 'signals' in f),
      'whole_ROI_seconds':exited-roi if exited is not None and roi is not None else None,
      'RF_calls':len(completed_rf),'RF_gaps_seconds':sum(g['seconds'] for g in gaps),
      'RF_class_histogram':dict(Counter(r['prediction'] for r in completed_rf)),'actions':actions,
      'BE_final_state':be_final,'BE_start_event':be_event,'classification_scope':'scheduled_diagnostic_only' if physical else 'actual_alarm_triggered','scope':p['role'],
      'pressure_cleanup':pressure_cleanup,'pressure_ready_seconds':injection.ready,'pressure_stop_seconds':injection.stopped,
      'pressure_evidence':evidence(reports,imc_rows,worker_rows,sampler.rows if sampler else [],injection.ready if injection.ready is not None else (roi+60 if roi is not None else switch)) if switch is not None else None}
    for target in p['reference_qos_ms']:
        result[f'high_violation_ratio_{target}ms']=sum(r['p99_ms']>target for r in high_reports)/len(high_reports) if high_reports else None
    save(out/'summary.json',result)
    print(json.dumps({'case':case['id'],'status':result['status'],'requests':len(values),'P99_ms':result['pooled_p99_ms'],
         'actions':len(actions),'RF_calls':len(completed_rf),'failed_checks':[k for k,v in checks.items() if not v],'failure':failure}),flush=True)
    return result

