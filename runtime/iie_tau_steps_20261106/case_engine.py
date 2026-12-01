"""Independent S0/S2/S3/S4 tau-and-step policies;all keep initialbaseline."""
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
from support import HERE, ROOT, PREP, OLD, MODEL, RF_FEATURES, IMAGE, command, inspect, save, sha, protocol, identities, load_base, asset_check, Signals
from runtime import Session, Actor, Reporter
from input_driver import Driver
from atomic_io import set_qps
from clock_guard import inspect_latencies
from tau_policy import ActivePolicy



def run_case(root,case,p,tau,base,frozen):
    if (case['mode']!='I' or case['with_be'] or case['observer'] or p['iie_cpu_step']!=(None if case['strategy']=='S4' else 1)
            or p['initial_cores']!=3 or p['max_cores']!=6 or case['strategy'] not in ['S0','S2','S3','S4'] or p['initial_ways']!=8 or p['max_ways']!=8):
        raise ValueError('Only declared fourgroup frozenbaseline/max6/noBE/fixed8way runs are allowed')
    out=root/case['id'];out.mkdir();(out/'captured').mkdir();backup=out/'original_app_files';backup.mkdir()
    save(out/'case.json',case)
    save(out/'effective_protocol.json',p)
    original=base.snapshot('xapian');cat=command(['sudo','-n','pqos','--iface=os','-s'])
    if original['cpuset']!='0-2' or original['memory_limit']!=16*1024**3 or original['cpu_quota']!=0 or base.app_pids('xapian'):
        raise RuntimeError('Unexpected or busy initial Xapian')
    if inspect('xapian')['HostConfig']['CpusetMems']!='0':raise RuntimeError('Unexpected initial NUMA')
    donors={n:inspect(n) for n in ['FM','SC']}
    for n in ['FM','SC','moses','img-dnn']:
        top=command(['docker','top',n,'-eo','pid,comm'])
        if any(x in top for x in ['freqmine','streamcluster','moses_integrat','img-dnn_integrat']):raise RuntimeError('Other benchmark active')
    for name in base.FILES:command(['docker','cp','xapian:'+base.APP+'/'+name,str(backup/name)])
    with MODEL.open('rb') as f:model=pickle.load(f)
    if model.n_features_in_!=10 or model.classes_.tolist()!=[0,1,2,3]:raise RuntimeError('Historical RF model changed')
    owner=uuid.uuid4().hex;be='lias-control-'+owner[:16] if case['with_be'] else None
    actor=Actor(base,be,owner,cat)
    expected=p['low_qps']*case['switch_seconds']+case['high_qps']*case['high_seconds']
    save(out/'budget.json',{'expected_requests':expected,'tau':tau,'tau_role':'old temporary preflight threshold' if case['id'].startswith('pre_') else 'independent calibration/evaluation'})
    (out/'cat_original.txt').write_text(cat)
    save(out/'manifest.json',{'source_identities':frozen,'owner':owner,'BE_container':be,'original':original,
          'original_file_sha256':{n:sha(backup/n) for n in base.FILES},'RF_features_order':RF_FEATURES})
    signal=Signals(p['eie_features'],p['iie_features'],p['baseline_frames'],p['ucl_window'],p['alpha'],p['ucl_L'],p['floor_native_units_per_second'])
    settings=p['closedloop_spec']
    control=ActivePolicy(case['strategy'],p['iie_features'],tau,settings['transition_seconds'],
                         settings['fit_frames'],p['consecutive'],p['floor_native_units_per_second'],
                         settings['maximum_contiguous_gap_seconds'],p['max_cores'],settings['smoothing_beta'])
    events=list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
    app=pid=main=None;created=False;driver=reporter=None;roi=exited=None;ucl_ready=None
    failure=None;errors=[];frames=[];reports=[];sessions=[];decisions=[];actions=[];gaps=[];be_final=None
    start=time.monotonic();elapsed=lambda:time.monotonic()-start
    heartbeat=0.;last_be_check=0.;be_live=False
    trace=(out/'frames.jsonl').open('w')
    journal=(out/'decisions.jsonl').open('w')

    def parse_report_clock(payload):
        report=base.parse_report(payload)
        if report['p99_ms']<0 or report['p99_ms']>(elapsed()+1.)*1000:
            save(out/'report_clock_failure.json',{'payload':payload,'report':report,'elapsed_seconds':elapsed()})
            raise RuntimeError('Measured latency exceeds elapsed run time; preserve and stop')
        return report

    def readback():
        return {'resources':base.snapshot('xapian'),'numa':inspect('xapian')['HostConfig']['CpusetMems'],
                'CAT':command(['sudo','-n','pqos','--iface=os','-s']),'observed_seconds':elapsed()}

    def record_frames(rows, suppress=False):
        nonlocal ucl_ready
        actionable=[]
        for f in rows:
            f['stream_frame_id']=len(frames)
            f['observed_seconds']=elapsed()
            f['eligible_roi']=roi is not None and f['begin_seconds']>=roi+1
            f['suppress_detector']=suppress
            if f['kind']=='main' and f['eligible_roi'] and not suppress:
                obs=signal.update(f['rates'] if f['valid'] else None)
                f['signals']=obs
                if obs.get('ucl_ready') and ucl_ready is None:ucl_ready=f['end_seconds']
                state=control.observe(f['stream_frame_id'],f['begin_seconds'],f['end_seconds'],
                    f['observed_seconds'],f['rates'] if f['valid'] else None,obs,signal.baseline,actor.cores)
                f['policy']=state
                ticket=state['ticket']
                if ticket is not None:
                    f['ticket']=ticket
                    actionable.append((f,ticket))
            frames.append(f);trace.write(json.dumps(f)+'\n');trace.flush()
        return actionable

    def new_main():
        session=Session(out,'main',sum(s.kind=='main' for s in sessions),events,pid,start,p)
        sessions.append(session);return session


    try:
        if be:
            args=['docker','create','--pull','never','--name',be,'--label','lias.core_control='+owner,
              '--network','none','--cpuset-cpus','3-9','--cpuset-mems','0','--memory','8g','--memory-swap','8g','--pids-limit','256',
              '--mount','type=bind,src='+str(PREP/'assets')+',dst=/lias-input,readonly',
              '--env','OMP_NUM_THREADS='+str(p['be_threads']),'--workdir','/tmp',IMAGE,
              '/lias-input/freqmine','/tmp/webdocs_250k.dat','11000']
            save(out/'BE_launch.json',args);command(args);created=True
            command(['docker','cp',str(PREP/'assets/webdocs_250k.dat'),be+':/tmp/webdocs_250k.dat'],timeout=60)
        save(out/'initial_allocation.json',actor.apply(p['initial_cores'],p['initial_ways']))
        save(out/'initial_readback.json',readback())
        set_qps(command,base.APP,p['low_qps'])
        env={'TBENCH_QPS':p['low_qps'],'TBENCH_MAXREQS':expected,'TBENCH_WARMUPREQS':p['low_qps']*p['warmup_seconds'],
             'TBENCH_MINSLEEPNS':100000,'TBENCH_RANDSEED':case['seed'],'TBENCH_TERMS_FILE':p['input_root']+'/terms.in'}
        launch=['docker','exec','--workdir',base.APP]
        for k,v in env.items():launch+=['--env',f'{k}={v}']
        launch+=['xapian',base.APP+'/xapian_integrated','-n',str(p['threads']),'-d',p['input_root']+'/wiki','-r','1000000000']
        save(out/'LC_launch.json',launch)
        with (out/'application.log').open('w') as log:
            app=subprocess.Popen(launch,stdout=log,stderr=subprocess.STDOUT)
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                matches=base.app_pids('xapian')
                if len(matches)==1:pid=matches[0];break
                if app.poll() is not None:raise RuntimeError('Application exited during startup')
                time.sleep(.1)
            if pid is None:raise RuntimeError('No unique application PID')
            main=new_main();driver=Driver(case,p,be,base.APP,start,out);driver.thread.start()
            reporter=Reporter(base.APP,(backup/'latency_of_last_second.txt').read_text(),parse_report_clock,start,out,driver.set_roi)
            reporter.thread.start()
            while app.poll() is None:
                if elapsed()>p['case_deadline_seconds']:raise TimeoutError('Retained censored/incomplete run: case deadline')
                if driver.error:raise RuntimeError('Input driver: '+driver.error)
                if reporter.error:raise RuntimeError('Independent reporter: '+reporter.error)
                if main is None:break
                if main.process.poll() is not None and app.poll() is None:
                    if pid not in base.app_pids('xapian'):
                        app.wait(timeout=5);break
                    raise RuntimeError('Main collector stopped while LC active')
                roi=reporter.roi_value()
                # Process at most one physical interval before allowing a synchronous RF switch.
                rows=main.poll()
                for pos,f in enumerate(rows):
                    tickets=record_frames([f])
                    if not tickets:continue
                    frame,ticket=tickets[0]
                    plan={**ticket,'resolved_seconds':elapsed(),'RF':None,'observer_only':False}
                    if app.poll() is not None:
                        plan['cancelled_at_application_end']=True
                        decisions.append(plan);journal.write(json.dumps(plan)+'\n');journal.flush()
                        break
                    decisions.append(plan);journal.write(json.dumps(plan)+'\n');journal.flush()
                    before=elapsed();applied=actor.apply(plan['to_cores'],plan['to_ways'])
                    action={**plan,'start_seconds':before,'verified_seconds':elapsed(),'verified':True,**applied}
                    actions.append(action);save(out/'actions.json',actions)
                    control.intervene(action)
                    save(out/'policy_parameters.json',control.snapshot())
                    save(out/f'action_{len(actions):02d}_readback.json',readback())
                    print(json.dumps({'case':case['id'],'strategy':case['strategy'],'action':len(actions),
                        'IIE':plan['value'],'threshold':plan['threshold'],'cores':actor.cores,'ways':actor.ways}),flush=True)
                if be and elapsed()-last_be_check>=1:
                    state=actor.be_state();be_live=be_live or state['Running'];last_be_check=elapsed()
                if elapsed()-heartbeat>=10:
                    save(root/'progress.json',{'running':case['id'],'elapsed_seconds':elapsed(),'roi_seconds':roi,'actions':len(actions),
                           'RF_calls':sum(s.kind=='rf' for s in sessions),'cores':actor.cores,'ways':actor.ways})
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
        if be:
            starts=[e for e in driver.snapshot() if e['kind']=='BE']
            if not starts:raise RuntimeError('Planned BE never started')
            while True:
                state=actor.be_state()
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
        if created:
            try:
                d=inspect(be)
                if d['Config']['Labels'].get('lias.core_control')!=owner:raise RuntimeError('Refuse cleanup of unowned BE')
                save(out/'BE_before_cleanup.json',d)
                if d['State']['Running']:command(['docker','stop','--time','5',be],timeout=15)
                log=subprocess.run(['docker','logs',be],text=True,capture_output=True,check=True)
                (out/'BE.log').write_text(log.stdout+log.stderr);command(['docker','rm',be])
            except BaseException as exc:errors.append('BE_cleanup:'+str(exc))
        try:
            if pid is not None and pid in base.app_pids('xapian'):
                command(['sudo','-n','kill','-TERM',str(pid)])
                try:app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in base.app_pids('xapian'):command(['sudo','-n','kill','-KILL',str(pid)])
                    app.wait(timeout=5)
        except BaseException as exc:errors.append('LC_cleanup:'+str(exc))
        for session in sessions:
            try:record_frames(session.stop(),suppress=True)
            except BaseException as exc:errors.append('perf_cleanup:'+str(exc))
        for name in base.FILES:
            try:command(['docker','cp','xapian:'+base.APP+'/'+name,str(out/'captured'/name)])
            except BaseException as exc:errors.append('capture:'+name+':'+str(exc))
        for name in base.FILES:
            try:command(['docker','cp',str(backup/name),'xapian:'+base.APP+'/'+name])
            except BaseException as exc:errors.append('restore:'+name+':'+str(exc))
        errors+=actor.restore(original['cpuset'])
        trace.close();journal.close()
    driver_events=driver.snapshot() if driver else []
    reports=reporter.snapshot() if reporter else []
    report_stats=reporter.record() if reporter else None
    save(out/'reporter_stats.json',report_stats)
    save(out/'driver_events.json',driver_events);save(out/'reports.json',reports);save(out/'actions.json',actions)
    save(out/'RF_gaps.json',gaps);save(out/'sessions.json',[s.record() for s in sessions])
    policy_parameters=control.snapshot()
    save(out/'policy_parameters.json',policy_parameters)
    restored={'files':{n:command(['docker','exec','xapian','sha256sum',base.APP+'/'+n]).split()[0]==sha(backup/n) for n in base.FILES},
      'LC_resources':base.snapshot('xapian')==original,'CAT':command(['sudo','-n','pqos','--iface=os','-s'])==cat,
      'donors':all(inspect(n)==d for n,d in donors.items()),'no_LC_process':not base.app_pids('xapian'),
      'no_owned_BE':not command(['docker','ps','-aq','--filter','label=lias.core_control='+owner]).strip(),
      'source_identity':identities()==frozen}
    restore_ok=all(restored['files'].values()) and all(v for k,v in restored.items() if k!='files')
    binary=out/'captured/lats.bin';raw=np.fromfile(binary,dtype=np.uint64) if binary.exists() else np.array([],dtype=np.uint64)
    fresh=bool(raw.size) and raw.size%3==0 and sha(binary)!=sha(backup/'lats.bin')
    values=raw.reshape(-1,3)/1e6 if fresh else np.zeros((0,3))
    active=[f for f in frames if f['kind']=='main' and f['eligible_roi'] and f['full_interval'] and exited is not None and f['end_seconds']<=exited]
    valid=[f for f in active if f['valid']]
    expected_slots=0
    for s in sessions:
        if s.kind!='main' or roi is None or exited is None or s.stop_requested is None:continue
        offset=max(0.,roi+1-(s.started-start))
        last_slot=math.floor(min(s.stop_requested-start,exited)-(s.started-start))
        expected_slots+=max(0,last_slot-math.ceil(offset))
    active_coverage=min(1.,len(valid)/max(1,expected_slots))
    full_fraction=len(valid)/len(active) if active else 0.
    switch=next((e['observed_seconds'] for e in driver_events if e['kind']=='qps'),None)
    high_reports=[r for r in reports if switch is not None and r['observed_seconds']>=switch+p['phase_guard_seconds']]
    high_iie=[f['signals']['iie'] for f in valid if f.get('signals',{}).get('state')=='observed' and switch is not None and f['begin_seconds']>=switch+p['phase_guard_seconds']]
    be_event=next((e for e in driver_events if e['kind']=='BE'),None)
    planned_times=[e['start_seconds'] for e in driver_events]
    completed_rf=[d['RF'] for d in decisions if d.get('RF') is not None]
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
      'enough_calibration_IIE_samples':not case['observer'] or len(high_iie)>=p['minimum_calibration_high_iie_samples'],
      'BE_normal_completion':not case['with_be'] or be_final is not None and be_final['ExitCode']==0 and not be_final['OOMKilled'],
      'no_cleanup_errors':not errors,'restored':restore_ok}
    result={'clock_integrity':clock,'case':case,'status':'passed' if all(checks.values()) else 'failed','checks':checks,'failure':failure,'cleanup_errors':errors,
      'restoration':restored,'expected_requests':expected,'requests':len(values),'exact_count_match':len(values)==expected,
      'latency_sha256':sha(binary) if binary.exists() else None,'roi_seconds':roi,'LC_exit_seconds':exited,'qps_write_seconds':switch,
      'UCL_ready_seconds':ucl_ready,'baseline':signal.baseline,'floored_features':[k for k,v in (signal.baseline or {}).items() if v<p['floor_native_units_per_second']],
      'report_count':len(reports),'high_report_count':len(high_reports),'reporter_stats':report_stats,'high_iie_values':high_iie,'tau':tau,
      'pooled_p99_ms':float(np.percentile(values[:,2],99)) if len(values) else None,
      'active_full_frames':len(active),'valid_main_frames':len(valid),'nominal_active_slots':expected_slots,'active_monitor_coverage':active_coverage,
      'whole_ROI_valid_observed_seconds':sum(f['interval_seconds'] for f in valid),
      'whole_ROI_detector_processed_seconds':sum(f['interval_seconds'] for f in valid if 'signals' in f),
      'whole_ROI_seconds':exited-roi if exited is not None and roi is not None else None,
      'RF_calls':len(completed_rf),'RF_gaps_seconds':sum(g['seconds'] for g in gaps),
      'RF_class_histogram':dict(Counter(r['prediction'] for r in completed_rf)),'actions':actions,
      'BE_final_state':be_final,'BE_start_event':be_event,'scope':p['role'],
      'policy_parameters':policy_parameters}
    for target in p['reference_qos_ms']:
        result[f'high_violation_ratio_{target}ms']=sum(r['p99_ms']>target for r in high_reports)/len(high_reports) if high_reports else None
    save(out/'summary.json',result)
    print(json.dumps({'case':case['id'],'status':result['status'],'requests':len(values),'P99_ms':result['pooled_p99_ms'],
         'actions':len(actions),'RF_calls':len(completed_rf),'failed_checks':[k for k,v in checks.items() if not v],'failure':failure}),flush=True)
    return result
