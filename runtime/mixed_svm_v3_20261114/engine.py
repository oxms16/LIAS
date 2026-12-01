"""Fixed-per-run resources, own-QPS warmup, continuous originalRF10 sampling."""
import json
import math
import subprocess
import time
import uuid
from pathlib import Path
import numpy as np
from design import save,sha,label_frame,FEATURES,read,main_features,joint_features
from support import command,inspect,MODEL,identities
from runtime import Session,Reporter
from actor import OwnedActor
from pressure import Injection
from driver import Driver
from monitoring import IMC,Sampler,evidence
from atomic_io import set_qps
from clock_guard import inspect_latencies
from signals import Signals,Bank
from shadow import observe as shadow_observe
from svm_inference import FrozenSVM


def run_case(root,case,p,base,frozen):
    out=root/case['id'];out.mkdir();backup=out/'original_app_files';backup.mkdir();(out/'captured').mkdir()
    save(out/'case.json',case);save(out/'effective_protocol.json',p)
    original=base.snapshot('xapian');cat=command(['sudo','-n','pqos','--iface=os','-s'])
    assert original['cpuset']=='0-2' and original['memory_limit']==16*1024**3 and original['cpu_quota']==0 and not base.app_pids('xapian')
    assert inspect('xapian')['HostConfig']['CpusetMems']=='0'
    donors={n:inspect(n) for n in ['FM','SC']}
    for name in base.FILES:command(['docker','cp','xapian:'+base.APP+'/'+name,str(backup/name)])
    model=FrozenSVM()
    assert sha(Path(__file__).parent/'SVM_candidate.joblib')==read(Path(__file__).parent/'model_identity.json')['model_sha256']
    signal=Signals(p['eie_features'],p['iie_features'],p['baseline_frames'],p['ucl_window'],p['alpha'],p['ucl_L'],p['floor_native_units_per_second'])
    bank=Bank(p,p['source_spec']['tau']);ucl_ready=None;previous_shadow=False
    owner=uuid.uuid4().hex;witness='lias-rf-point-'+owner[:16]
    actor=OwnedActor(base,witness,owner,cat,case,p,out);start=time.monotonic();elapsed=lambda:time.monotonic()-start
    injection=Injection(case,p,out,start);driver=reporter=sampler=imc=rf=app=pid=None
    frames=[];joint_frames=[];rf_frames=[];imc_rows=[];worker_rows=[];predictions=[];roi=exited=None;failure=None;errors=[];cleanup=None
    trace=(out/'frames.jsonl').open('w');prediction_trace=(out/'predictions.jsonl').open('w');raw_trace=(out/'joint_frames.jsonl').open('w')
    save(out/'manifest.json',dict(source_identities=frozen,owner=owner,model_sha256=sha(Path(__file__).parent/'SVM_candidate.joblib'),features=FEATURES,main_features=main_features(),joint_features=joint_features(),
                                  original=original,original_file_sha256={n:sha(backup/n) for n in base.FILES}))
    (out/'cat_original.txt').write_text(cat)
    def parse_report(payload):
        r=base.parse_report(payload)
        if r['p99_ms']<0 or r['p99_ms']>(elapsed()+1)*1000:raise RuntimeError('Impossible report timing')
        return r
    def project(raw,names,kind):
        selected={n:raw['events'][n] for n in names};good=all(v['valid'] for v in selected.values())
        return dict(kind=kind,segment=0,stream_frame_id=raw['stream_frame_id'],perf_seconds=raw['perf_seconds'],
                    begin_seconds=raw['begin_seconds'],end_seconds=raw['end_seconds'],observed_seconds=raw['observed_seconds'],
                    interval_seconds=raw['interval_seconds'],full_interval=raw['full_interval'],events=selected,
                    perf_valid=good,valid=bool(good and raw['full_interval']),
                    rates={n:v['count']/raw['interval_seconds'] for n,v in selected.items()} if good else {})
    def record(rows):
        nonlocal ucl_ready,previous_shadow
        for raw in rows:
            raw.update(stream_frame_id=len(joint_frames),observed_seconds=elapsed())
            joint_frames.append(raw);raw_trace.write(json.dumps(raw)+'\n');raw_trace.flush()
            f=project(raw,main_features(),'main');r=project(raw,FEATURES,'rf')
            eligible=roi is not None and f['begin_seconds']>=roi+1
            f['eligible_roi']=bool(eligible);f['suppress_detector']=False
            if eligible:
                common=signal.update(f['rates'] if f['valid'] else None);f['signals']=common
                channels,iie=bank.observe(f,common);f['source_detectors']=channels;f['iie_observer']=iie
                shadow=shadow_observe(channels,iie);shadow['new_request_edge']=shadow['would_request_classifier'] and not previous_shadow
                previous_shadow=shadow['would_request_classifier'];f['shadow']=shadow
                if common.get('ucl_ready') and ucl_ready is None:ucl_ready=f['observed_seconds']
            r.update(input_vector=None,prediction=None)
            if eligible and r['valid']:
                vector=[round(r['events'][event]['count']) for event in FEATURES]
                prediction,decision,votes=model.infer([vector]);prediction=int(prediction[0])
                r.update(input_vector=vector,prediction=prediction)
                row=dict(frame_id=r['stream_frame_id'],begin_seconds=r['begin_seconds'],end_seconds=r['end_seconds'],
                         observed_seconds=r['observed_seconds'],input_vector=vector,prediction=prediction,
                         decision=decision[0].tolist(),votes=votes[0].tolist(),allocation=dict(cores=3,ways=8),
                         role='continuous_diagnostic_only',actual_alarm_classifier_call=None)
                predictions.append(row);prediction_trace.write(json.dumps(row)+'\n');prediction_trace.flush()
            rf_frames.append(r);frames.append(f);trace.write(json.dumps(f)+'\n');trace.flush()
    def mid_readback():
        ready=read(out/'pressure_PID_COS3.json')['seconds'] if case['external']=='cache' and (out/'pressure_PID_COS3.json').exists() else injection.ready
        if injection.active and ready is not None and elapsed()>=ready+15 and not (out/'pressure_mid_readback.json').exists():
            row=actor.readback();row.update(observed_seconds=elapsed(),pressure_inspect=inspect(injection.name),pressure_pids=injection.pids())
            save(out/'pressure_mid_readback.json',row)
    try:
        actor.prepare();actor.apply(case['cores'],case['ways']);save(out/'initial_readback.json',actor.readback())
        save(out/'pmu_initial.json',dict(interval_ms=Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()))
        injection.prepare();set_qps(command,base.APP,case['qps'])
        payload=command(['docker','exec','xapian','cat',base.APP+'/RPS_NOW']);assert int(payload)==case['qps']
        save(out/'initial_qps.json',dict(qps=case['qps'],payload=payload,seconds=elapsed()))
        imc=IMC(out,start,p)
        env=dict(TBENCH_QPS=case['qps'],TBENCH_MAXREQS=case['expected_requests'],TBENCH_WARMUPREQS=case['warmup_requests'],
                 TBENCH_MINSLEEPNS=100000,TBENCH_RANDSEED=case['seed'],TBENCH_TERMS_FILE=p['input_root']+'/terms.in')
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
                if app.poll() is not None:raise RuntimeError('LC exited in startup')
                time.sleep(.1)
            if pid is None:raise RuntimeError('No unique LC PID')
            rf=Session(out,'joint',0,joint_features(),pid,start,p)
            driver=Driver(case,p,injection,start,out,base.APP);driver.thread.start()
            sampler=Sampler(pid,injection,start,out);sampler.thread.start()
            reporter=Reporter(base.APP,(backup/'latency_of_last_second.txt').read_text(),parse_report,start,out,driver.set_roi);reporter.thread.start()
            heartbeat=0.
            while app.poll() is None:
                if elapsed()>p['case_deadline_seconds']:raise TimeoutError('Retained incomplete case; no retry')
                if driver.error or reporter.error or sampler.error:raise RuntimeError(str([driver.error,reporter.error,sampler.error]))
                if rf.process.poll() is not None:
                    if pid not in base.app_pids('xapian'):app.wait(timeout=5);break
                    raise RuntimeError('RF collector stopped while LC active')
                roi=reporter.roi_value();record(rf.poll());injection.check_alive();mid_readback()
                if elapsed()-heartbeat>=10:
                    save(root/'progress.json',dict(running=case['id'],ordinal=case['ordinal'],planned=case['planned'],
                                                  elapsed_seconds=elapsed(),roi_seconds=roi,predictions=len(predictions),cores=case['cores'],ways=case['ways'],qps=driver.current_qps))
                    heartbeat=elapsed()
                time.sleep(.06)
            exited=elapsed();roi=reporter.roi_value();record(rf.stop())
            app.wait(timeout=5);assert app.returncode==0
            driver.stop();reporter.stop()
            save(out/'final_readback.json',actor.readback())
            save(out/'pmu_final.json',dict(interval_ms=Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()))
            save(out/'final_qps.json',dict(payload=command(['docker','exec','xapian','cat',base.APP+'/RPS_NOW']),seconds=elapsed()))
    except BaseException as e:failure=dict(type=type(e).__name__,message=str(e),stderr=getattr(e,'stderr',None),censored_at_deadline=isinstance(e,TimeoutError))
    finally:
        for name,obj,method in [('driver',driver,'stop'),('reporter',reporter,'stop'),('sampler',sampler,'stop')]:
            if obj:
                try:getattr(obj,method)()
                except BaseException as e:errors.append(name+':'+str(e))
        for name,obj in [('imc',imc),('worker',injection.worker)]:
            if obj:
                try:
                    rows=obj.stop();save(out/(name+'_frames.json'),rows);save(out/(name+'_session.json'),obj.record())
                    if name=='imc':imc_rows=rows
                    else:worker_rows=rows
                except BaseException as e:errors.append(name+':'+str(e))
            else:save(out/(name+'_frames.json'),[])
        try:cleanup=injection.finish();save(out/'pressure_cleanup.json',cleanup)
        except BaseException as e:errors.append('pressure_cleanup:'+str(e))
        try:
            if pid is not None and pid in base.app_pids('xapian'):
                command(['sudo','-n','kill','-TERM',str(pid)])
                try:app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in base.app_pids('xapian'):command(['sudo','-n','kill','-KILL',str(pid)])
                    app.wait(timeout=5)
        except BaseException as e:errors.append('LC_cleanup:'+str(e))
        if rf:
            try:record(rf.stop())
            except BaseException as e:errors.append('RF_cleanup:'+str(e))
        for name in base.FILES:
            try:command(['docker','cp','xapian:'+base.APP+'/'+name,str(out/'captured'/name)])
            except BaseException as e:errors.append('capture:'+name+':'+str(e))
        for name in base.FILES:
            try:command(['docker','cp',str(backup/name),'xapian:'+base.APP+'/'+name])
            except BaseException as e:errors.append('file_restore:'+name+':'+str(e))
        try:actor.cleanup()
        except BaseException as e:errors.append('witness_cleanup:'+str(e))
        errors+=actor.restore(original['cpuset']);trace.close();prediction_trace.close();raw_trace.close()
    reports=reporter.snapshot() if reporter else [];stats=reporter.record() if reporter else None;events=driver.snapshot() if driver else []
    save(out/'reports.json',reports);save(out/'reporter_stats.json',stats);save(out/'driver_events.json',events)
    save(out/'sessions.json',[rf.record()] if rf else [])
    for row in predictions:row.update(label_frame(row,case,roi,injection.ready,injection.stopped,events))
    save(out/'predictions.json',predictions);save(out/'rf_frames.json',rf_frames);save(out/'actions.json',[])
    with (out/'predictions.jsonl').open('w') as stream:
        for row in predictions:stream.write(json.dumps(row)+'\n')
    restoration=dict(files={n:command(['docker','exec','xapian','sha256sum',base.APP+'/'+n]).split()[0]==sha(backup/n) for n in base.FILES},
                     LC_resources=base.snapshot('xapian')==original,CAT=command(['sudo','-n','pqos','--iface=os','-s'])==cat,
                     donors=all(inspect(n)==v for n,v in donors.items()),no_LC_process=not base.app_pids('xapian'),
                     no_owned_witness=not command(['docker','ps','-aq','--filter','label=lias.core_control='+owner]).strip(),
                     pressure_removed=bool(cleanup and cleanup['restored']),source_identity=identities()==frozen)
    restored=all(restoration['files'].values()) and all(v for k,v in restoration.items() if k!='files')
    path=out/'captured/lats.bin';raw=np.fromfile(path,dtype=np.uint64) if path.exists() else np.array([],dtype=np.uint64)
    fresh=bool(raw.size) and raw.size%3==0 and sha(path)!=sha(backup/'lats.bin');raw=raw.reshape(-1,3) if fresh else np.zeros((0,3),dtype=np.uint64)
    clock=inspect_latencies(raw,exited if exited is not None else elapsed(),reports)
    active=[f for f in frames if roi is not None and exited is not None and f['begin_seconds']>=roi+1 and f['end_seconds']<=exited and f['full_interval']]
    valid=[f for f in active if f['valid']];coverage=len(valid)/max(1,len(active))
    observed_seconds=sum(f['interval_seconds'] for f in valid);wall_seconds=exited-roi-1 if exited and roi else 0
    rf_active=[f for f in rf_frames if roi is not None and exited is not None and f['begin_seconds']>=roi+1 and f['end_seconds']<=exited and f['full_interval']]
    rf_valid=[f for f in rf_active if f['valid']]
    rf_coverage=len(rf_valid)/max(1,len(rf_active))
    expected=[(e['kind'],e['role'],e['seconds'],e['qps']) for e in case['events']]
    actual=[(e['kind'],e['role'],e['scheduled_roi_seconds'],e['requested_qps']) for e in events]
    first_event=min((e['start_seconds'] for e in events),default=float('inf'))
    before=[r for r in predictions if roi is not None and r['begin_seconds']>=roi+1 and r['end_seconds']<=first_event]
    selected=[r for r in predictions if r['scored']]
    pressure_evidence=evidence(reports,imc_rows,worker_rows,sampler.rows if sampler else [],injection.ready if injection.ready is not None else (roi+90 if roi is not None else 90))
    save(out/'pressure_evidence.json',pressure_evidence)
    checks=dict(LC_exit0=app is not None and app.returncode==0,fresh_binary=fresh,count_within9=abs(len(raw)-case['expected_requests'])<=9,
                clock_integrity=clock['passed'],valid_main_coverage=coverage>=.9 and observed_seconds/max(1,wall_seconds)>=.9,
                valid_RF_coverage=rf_coverage>=.9 and sum(f['interval_seconds'] for f in rf_valid)/max(1,wall_seconds)>=.9,
                enough_before=len(before)>=20,enough_selected=len(selected)>=60,initial_baseline_ready=ucl_ready is not None and ucl_ready<first_event,
                input_events=actual==expected,
                driver_timely=all(0<=e['start_seconds']-e['roi_seconds']-e['scheduled_roi_seconds']<=p['maximum_driver_start_lateness_seconds'] for e in events),
                reporter_timely=stats is not None and stats['error'] is None and stats['maximum_poll_gap_seconds']<=p['maximum_report_poll_gap_seconds'],
                pressure_lifecycle=case['external']=='none' or bool(cleanup and cleanup['planned_stop'] and cleanup['live_before_our_stop'] and not cleanup['oom_killed']),
                initial_and_final_allocation=(out/'initial_readback.json').exists() and (out/'final_readback.json').exists(),
                no_resource_actions=True,IMC_coverage=len([f for f in imc_rows if f['valid']])>=case['nominal_roi_seconds']*.8,
                no_errors=failure is None and not errors,restored=restored)
    result=dict(case=case,status='passed' if all(checks.values()) else 'failed',checks=checks,failure=failure,cleanup_errors=errors,
                restoration=restoration,roi_seconds=roi,LC_exit_seconds=exited,requests=len(raw),expected_requests=case['expected_requests'],
                pooled_p99_ms=float(np.percentile(raw[:,2],99))/1e6 if len(raw) else None,latency_sha256=sha(path) if path.exists() else None,
                clock_integrity=clock,RF_samples=len(predictions),valid_full_RF_frames=len(valid),RF_coverage=rf_coverage,main_coverage=coverage,main_formula_frames=sum('signals' in f for f in frames),
                UCL_ready_seconds=ucl_ready,baseline=signal.baseline,policy_parameters=bank.snapshot(),tau=p['source_spec']['tau'],
                actual_alarm_classifier_calls=0,shadow_request_frames=sum(f.get('shadow',{}).get('would_request_classifier',False) for f in frames),
                pressure_ready_seconds=injection.ready,pressure_stop_seconds=injection.stopped,actions=[],
                RF_feature_order=FEATURES,model_sha256=sha(Path(__file__).parent/'SVM_candidate.joblib'),pressure_evidence=pressure_evidence)
    save(out/'policy_parameters.json',bank.snapshot());save(out/'summary.json',result)
    print(json.dumps(dict(case=case['id'],status=result['status'],requests=len(raw),RF_samples=len(predictions),failed_checks=[k for k,v in checks.items() if not v],failure=failure)),flush=True)
    return result
