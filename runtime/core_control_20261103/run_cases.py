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
from common import HERE, ROOT, PREP, OLD, MODEL, RF_FEATURES, IMAGE, command, inspect, save, sha, protocol, identities, load_base, asset_check, Signals
from controller import Controller
from runtime import Session, Actor, Driver, Reporter


def cases(p, phase):
    if phase=='calibration':
        out=[{'id':f'cal_q{q}_s{s}','mode':'B','observer':True,'seed':s,'with_be':False,
              'high_qps':q,'switch_seconds':p['calibration_switch_seconds'],
              'high_seconds':p['calibration_high_seconds']} for q in p['calibration_qps'] for s in p['calibration_seeds']]
        random.Random(p['order_seed']).shuffle(out);return out
    if phase=='preflight':
        return [{'id':f'pre_{m}_s{551+i}','mode':m,'observer':False,'seed':551+i,'with_be':True,
                 'high_qps':p['evaluation_high_qps'],'switch_seconds':p['qps_switch_seconds'],
                 'high_seconds':p['evaluation_high_seconds']} for i,m in enumerate(['A','I'])]
    order=['A','B','C','I'];random.Random(p['order_seed']+1).shuffle(order)
    return [{'id':f'eval_{m}_s{s}','mode':m,'observer':False,'seed':s,'with_be':True,
             'high_qps':p['evaluation_high_qps'],'switch_seconds':p['qps_switch_seconds'],
             'high_seconds':p['evaluation_high_seconds']} for i,s in enumerate(p['evaluation_seeds'])
            for m in order[i%4:]+order[:i%4]]


def run_case(root,case,p,tau,base,frozen):
    out=root/case['id'];out.mkdir();(out/'captured').mkdir();backup=out/'original_app_files';backup.mkdir()
    save(out/'case.json',case)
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
    control=Controller(case['mode'],tau,p,fallback_seed=case['seed']+42)
    events=list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
    app=pid=main=None;created=False;driver=reporter=None;roi=exited=None;ucl_ready=None
    failure=None;errors=[];frames=[];reports=[];sessions=[];decisions=[];actions=[];gaps=[];be_final=None
    start=time.monotonic();elapsed=lambda:time.monotonic()-start
    heartbeat=0.;last_be_check=0.;be_live=False
    trace=(out/'frames.jsonl').open('w')
    journal=(out/'decisions.jsonl').open('w')

    def record_frames(rows, suppress=False):
        nonlocal ucl_ready
        actionable=[]
        for f in rows:
            f['observed_seconds']=elapsed()
            f['eligible_roi']=roi is not None and f['begin_seconds']>=roi+1
            f['suppress_detector']=suppress
            if f['kind']=='main' and f['eligible_roi'] and not suppress:
                obs=signal.update(f['rates'] if f['valid'] else None)
                f['signals']=obs
                if obs.get('ucl_ready') and ucl_ready is None:ucl_ready=f['end_seconds']
                ticket=control.observe(obs,actor.cores,actor.ways)
                if ticket is not None:
                    f['ticket']=ticket
                    if ticket['eie_branch'] or ticket['iie_branch']:actionable.append((f,ticket))
            frames.append(f);trace.write(json.dumps(f)+'\n');trace.flush()
        return actionable

    def new_main():
        session=Session(out,'main',sum(s.kind=='main' for s in sessions),events,pid,start,p)
        sessions.append(session);return session

    def fresh_rf(ticket):
        nonlocal main
        gap={'start_seconds':elapsed(),'ticket_id':ticket['id']}
        record_frames(main.stop(),suppress=True);main=None;control.gap()
        rf=Session(out,'rf',sum(s.kind=='rf' for s in sessions),RF_FEATURES,pid,start,p);sessions.append(rf)
        selected=None;seen=[]
        try:
            deadline=time.monotonic()+p['rf_deadline_seconds']
            while time.monotonic()<deadline:
                rows=rf.poll();record_frames(rows,suppress=True);seen+=rows
                full=[f for f in rows if f['full_interval']]
                if any(not f['valid'] for f in full):raise RuntimeError('Fresh RF full interval failed runtime/PMU gate')
                if full:selected=full[-1];break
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
        prediction=int(model.predict(np.array([vector]))[0])
        result={'prediction':prediction,'input_vector':vector,'features':RF_FEATURES,
                'sample_begin_seconds':selected['begin_seconds'],'sample_end_seconds':selected['end_seconds'],
                'returned_seconds':elapsed(),'folder':str(rf.out),'ticket_id':ticket['id']}
        save(rf.out/'prediction.json',result)
        if app.poll() is None:main=new_main()
        return result

    try:
        if be:
            args=['docker','create','--pull','never','--name',be,'--label','lias.core_control='+owner,
              '--network','none','--cpuset-cpus','3-9','--cpuset-mems','0','--memory','8g','--memory-swap','8g','--pids-limit','256',
              '--mount','type=bind,src='+str(PREP/'assets')+',dst=/lias-input,readonly',
              '--env','OMP_NUM_THREADS='+str(p['be_threads']),'--workdir','/tmp',IMAGE,
              '/lias-input/freqmine','/tmp/webdocs_250k.dat','11000']
            save(out/'BE_launch.json',args);command(args);created=True
            command(['docker','cp',str(PREP/'assets/webdocs_250k.dat'),be+':/tmp/webdocs_250k.dat'],timeout=60)
        actor.apply(p['initial_cores'],p['initial_ways'])
        command(['docker','exec','xapian','sh','-c','printf "%s\\n" "$1" > "$2"','sh',str(p['low_qps']),base.APP+'/RPS_NOW'])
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
            reporter=Reporter(base.APP,(backup/'latency_of_last_second.txt').read_text(),base.parse_report,start,out,driver.set_roi)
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
                    frame,ticket=tickets[0];rf_result=None
                    if ticket['needs_rf']:
                        if pos+1<len(rows):record_frames(rows[pos+1:],suppress=True)
                        rf_result=fresh_rf(ticket)
                        if rf_result is None:
                            decisions.append({**ticket,'cancelled_at_application_end':True});break
                    plan=control.resolve(ticket,rf_result['prediction'] if rf_result else None)
                    plan.update({'trigger_end_seconds':frame['end_seconds'],'resolved_seconds':elapsed(),'RF':rf_result,'observer_only':case['observer']})
                    decisions.append(plan);journal.write(json.dumps(plan)+'\n');journal.flush()
                    if plan['changes_resources'] and not case['observer'] and app.poll() is None:
                        before=elapsed();applied=actor.apply(plan['to_cores'],plan['to_ways'])
                        action={**plan,'start_seconds':before,'verified_seconds':elapsed(),'verified':True,**applied}
                        actions.append(action);save(out/'actions.json',actions)
                        print(json.dumps({'case':case['id'],'action':len(actions),'EIE':plan['eie_branch'],'IIE':plan['iie_branch'],
                          'RF':rf_result['prediction'] if rf_result else None,'cores':actor.cores,'ways':actor.ways}),flush=True)
                    if ticket['needs_rf']:break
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
    checks={'driver_completed':failure is None and driver is not None and not driver.error,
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
    result={'case':case,'status':'passed' if all(checks.values()) else 'failed','checks':checks,'failure':failure,'cleanup_errors':errors,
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
      'BE_final_state':be_final,'BE_start_event':be_event,'scope':p['role']}
    for target in p['reference_qos_ms']:
        result[f'high_violation_ratio_{target}ms']=sum(r['p99_ms']>target for r in high_reports)/len(high_reports) if high_reports else None
    save(out/'summary.json',result)
    print(json.dumps({'case':case['id'],'status':result['status'],'requests':len(values),'P99_ms':result['pooled_p99_ms'],
         'actions':len(actions),'RF_calls':len(completed_rf),'failed_checks':[k for k,v in checks.items() if not v],'failure':failure}),flush=True)
    return result


def main(args):
    p=protocol();frozen=identities();base=load_base();asset_check();tau=None
    if args.phase=='preflight':tau=p['preflight_tau']
    if args.phase=='evaluation':
        if args.tau is None:raise ValueError('Frozen independent tau required')
        artifact=json.loads(args.tau.read_text())
        if artifact['source_identities']!=frozen:raise ValueError('Calibration source identity mismatch')
        for r in artifact['calibration_runs']:
            if sha(Path(r['summary_path']))!=r['summary_sha256']:raise ValueError('Calibration summary changed')
        tau=artifact['tau']
    selected=cases(p,args.phase)
    if args.only:
        if args.phase!='preflight':raise ValueError('Filter only permitted for preflight')
        selected=[c for c in selected if c['mode']==args.only]
    root=args.out.resolve();root.mkdir(parents=True,exist_ok=False)
    save(root/'protocol.json',{**p,'phase':args.phase,'cases':selected,'tau':tau})
    save(root/'manifest.json',{'source_identities':frozen,'phase':args.phase})
    completed=[]
    with contextlib.ExitStack() as stack:
        for path in [ROOT/'xapian_experiment.lock',HERE/'acquisition.lock']:
            f=stack.enter_context(path.open('a'));fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            for case in selected:
                save(root/'progress.json',{'running':case['id'],'completed':len(completed),'planned':len(selected)})
                r=run_case(root,case,p,tau,base,frozen);completed.append(r)
                if r['status']!='passed':raise RuntimeError('Preserve failed/censored attempt and stop without automatic retry')
        finally:
            summary={'completed':len(completed),'planned':len(selected),'passed':sum(r['status']=='passed' for r in completed),
                     'all_passed':len(completed)==len(selected) and all(r['status']=='passed' for r in completed)}
            save(root/'batch_summary.json',summary);save(root/'progress.json',{**summary,'running':None})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--phase',choices=['preflight','calibration','evaluation'],required=True)
    parser.add_argument('--tau',type=Path);parser.add_argument('--only',choices=['A','I']);parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute:parser.error('--execute required')
    main(args)
