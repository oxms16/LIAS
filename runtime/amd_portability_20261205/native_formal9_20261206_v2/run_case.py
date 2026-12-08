"""Actual counter-triggered native I/C case; scheduled inputs cannot create tickets."""
import argparse
import math
import os
from pathlib import Path
import signal
import struct
import subprocess
import time
from common_io import BASE,read,sha,save
from collector_support import wait_target,scope_usage,observe_cpu
from policy_adapter import make_controller
from terminal_observation import censor_ticket
from detector_bank import Bank
from input_driver import Driver
from native_perf import Session
from rf_inference import FrozenRF
from sampling import complete_pair,counter_rates
from signals_live import Signals


def main():
    parser=argparse.ArgumentParser();parser.add_argument('case');args=parser.parse_args()
    assert os.geteuid()!=0,'Native application and controller must run unprivileged'
    plan=read(BASE/'plan.json');case=next(c for c in plan['cases'] if c['name']==args.case)
    out=BASE/'runs'/case['name'];out.mkdir(parents=True,exist_ok=True)
    with (out/'started.json').open('x') as stream:stream.write('{}')
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    adapter=read(BASE/'adapter.json');events=read(BASE/'event_pool.json')['events']
    rf_features=read(BASE/'model_identity.json')['features']
    model=FrozenRF(BASE/'model_arrays.npz')
    common=Signals(adapter['eie_features'],adapter['iie_features'],20,20,.3,3)
    control=make_controller(plan,adapter['initial_tau'],Bank(adapter),case['mode'],case['seed'])
    app=(BASE/'assets_application/xapian').resolve();data=(BASE/'assets_inputs/tailbench.inputs/xapian').resolve()
    env={**os.environ,'LC_ALL':'C','LD_LIBRARY_PATH':str(app/'xapian-core-1.2.13/install/lib'),
        'TBENCH_QPS':str(case['initial_qps']),'TBENCH_MAXREQS':str(case['expected_records']),
        'TBENCH_WARMUPREQS':str(2*case['initial_qps']),'TBENCH_RANDSEED':str(case['seed']),
        'TBENCH_MINSLEEPNS':'100000','TBENCH_TERMS_FILE':str(data/'terms.in')}
    (out/'RPS_NOW').write_text(str(case['initial_qps'])+'\n')
    command=['taskset','-c','44,45',str(app/'xapian_integrated'),'-n','10','-d',str(data/'wiki'),'-r','1000000000']
    save(out/'spec.json',dict(case=case,plan=plan,source_manifest_sha256=sha(BASE/'source_manifest.json'),
        RF_identity_sha256=sha(BASE/'model_identity.json'),app_sha256=sha(app/'xapian_integrated'),
        initial_tau=adapter['initial_tau'],RF_features=rf_features,
        RF_events=rf_features+['cpu-clock'],RF_extra_clock='Software audit only; forest vector retains original10 ordered raw counts'))
    start=time.monotonic();elapsed=lambda:time.monotonic()-start
    save(out/'time_origin.json',dict(monotonic_seconds=start,realtime_seconds=time.time()))
    driver=Driver(case,plan,out,start)
    sessions=[];frames=[];reports=[];actions=[];rf_results=[];decisions=[];telemetry=[];censored=[]
    application=None;current=None;pair=None;roi=None;last_payload=None;next_cpu=0
    cores,ways=2,8;pending=None;resumed=0
    result=dict(passed=False,error=None,case=case['name'],counter_triggered_only=case['mode']!='S',mode=case['mode'])
    trace=(out/'frames.jsonl').open('w')
    def new_session(kind,interval,features):
        session=Session(out,kind,len(sessions),features,tids,start,interval);sessions.append(session);return session
    def record(row,suppress=False):
        nonlocal pair,resumed
        row['stream_frame_id']=len(frames);row['observed_seconds']=elapsed();row['suppress_detector']=suppress
        ticket=None
        if row['kind']=='main' and roi is not None and row['begin_seconds']>=roi+1 and not suppress:
            combined=None;override=None
            if current.interval_ms==500:
                half=common.half_second_iie(row);row['half_iie']=half
                override=control.s3.observe(row,half,common.baseline);row['half_policy']=override
                if pair is not None and complete_pair(pair,row):
                    rates=counter_rates([pair,row],events)
                    combined=dict(row,begin_seconds=pair['begin_seconds'],
                        interval_seconds=pair['interval_seconds']+row['interval_seconds'],rates=rates or {},valid=rates is not None)
                    row['paired_frame_id']=pair['stream_frame_id'];pair=None
                else:pair=row if row['valid'] and row['full_interval'] else None
            else:combined=row
            if combined is not None:
                observed=common.update(combined);row['signals']=observed
                row['source_detectors'],_,row['joint']=control.observe(combined,observed,common.baseline,cores,ways,policy_override=override)
                ticket=row['joint']['ticket']
                if current.interval_ms==1000 and row['joint']['policy']['phase']=='active' and row['joint']['policy']['ready']:resumed+=1
        frames.append(row);trace.write(__import__('json').dumps(row)+'\n');trace.flush()
        return ticket
    def stop_current():
        nonlocal current,pair
        if current:
            for row in current.stop():record(row,suppress=True)
            current=None
        pair=None;control.gap()
    def resolve(ticket,prediction):
        nonlocal cores,ways,current
        if application.poll() is not None:
            assert application.returncode==0
            censor_ticket(control,ticket,prediction,censored,elapsed(),'LC_completed_before_resource_request')
            return
        requested=control.resolve(ticket,prediction)
        action=None
        if requested['changes_resources']:
            request=dict(requested,target_pid=pid)
            save(out/('request_%03d.json'%ticket['id']),request)
            response_path=out/('response_%03d.json'%ticket['id']);deadline=time.monotonic()+8
            while not response_path.exists():
                assert time.monotonic()<deadline,'Root actuator response timeout'
                time.sleep(.025)
            response=read(response_path);assert response['passed'],response
            if response.get('normal_application_end_censored'):
                assert application.wait(timeout=2)==0
                censor_ticket(control,ticket,prediction,censored,elapsed(),'LC_completed_before_actuator')
                return
            action=dict(requested,verified=True,verified_seconds=response['verified_monotonic']-start,readback=response)
            actions.append(action);cores,ways=action['to_cores'],action['to_ways']
            common.intervened(action['verified_seconds'])
            print('ACTION %s #%s %sc/%sw RF=%s'%(case['name'],ticket['id'],cores,ways,prediction),flush=True)
        decisions.append(dict(ticket=ticket,prediction=prediction,resolved=requested,action_applied=action is not None))
        control.finish(requested,action)
        learning=control.s3.epoch is not None and len(control.s3.epoch['fit'])<10
        current=new_session('main',500 if learning else 1000,events)
        save(out/'actions.json',actions);save(out/'decisions.json',decisions);save(out/'policy.json',control.snapshot())
    try:
        with (out/'stdout.log').open('w') as log,(out/'stderr.log').open('w') as err:
            application=subprocess.Popen([str(BASE/'usage_wrapper'),str(out/'app.pid'),str(out/'cpu_usage.json'),*command],
                cwd=out,env=env,stdout=log,stderr=err,start_new_session=True)
            pid,tids=wait_target(application,out,app/'xapian_integrated');result.update(target_pid=pid,monitored_tids=tids)
            current=new_session('main',1000,events);driver.thread.start()
            while application.poll() is None:
                assert elapsed()<plan['case_deadline_seconds'],'Case wall deadline exceeded'
                assert driver.error is None,driver.error
                path=out/'latency_of_last_second.txt'
                if path.exists():
                    payload=path.read_text();lines=payload.strip().splitlines()
                    if len(lines)==3 and payload!=last_payload:
                        try:
                            report=dict(observed_seconds=elapsed(),requests=int(lines[1][4:]),p99_ns=int(lines[2]))
                            assert report['requests']>0 and report['p99_ns']>0
                            reports.append(report);last_payload=payload
                            if roi is None:roi=report['observed_seconds'];driver.roi=roi
                        except (ValueError,AssertionError):pass
                if elapsed()>=next_cpu:
                    telemetry.append(dict(seconds=elapsed(),**observe_cpu(pid,tids)));next_cpu=elapsed()+1
                    save(out/'progress.json',dict(seconds=elapsed(),RF_calls=len(rf_results),actions=len(actions),cores=cores,ways=ways))
                fresh=None;ticket=None
                for row in current.poll():
                    made=record(row,suppress=pending is not None and current.kind=='main')
                    if row['full_interval'] and not row['valid']:raise RuntimeError('Full perf frame failed PMU coverage')
                    if made is not None:
                        assert pending is None;pending=made;ticket=made
                    if current.kind=='rf' and row['valid'] and fresh is None:fresh=row
                if fresh is not None:
                    assert pending is not None and pending['needs_rf']
                    vector=[round(fresh['events'][e]['count']) for e in rf_features]
                    prediction,probability,votes=model.infer([vector]);pred=int(prediction[0])
                    rf_results.append(dict(ticket_id=pending['id'],frame_id=fresh['stream_frame_id'],input_vector=vector,
                        features=rf_features,prediction=pred,probabilities=probability[0].tolist(),votes=votes[0].tolist(),
                        sample_begin=fresh['begin_seconds'],sample_end=fresh['end_seconds'],returned_seconds=elapsed()))
                    stop_current();resolve(pending,pred);pending=None
                    save(out/'RF_results.json',rf_results)
                elif ticket is not None:
                    stop_current()
                    if ticket['needs_rf']:current=new_session('rf',1000,rf_features+['cpu-clock'])
                    else:resolve(ticket,None);pending=None
                elif current.kind=='main' and current.interval_ms==500 and control.s3.epoch is not None and len(control.s3.epoch['fit'])>=10:
                    stop_current();current=new_session('main',1000,events)
                time.sleep(.025)
            result['LC_exit_seconds_observed']=elapsed()
            stop_current();driver.stop()
        assert application.returncode==0 and driver.error is None
        raw=(out/'lats.bin').read_bytes();assert len(raw)%24==0
        records=list(struct.iter_unpack('<QQQ',raw));assert abs(len(records)-case['expected_records'])<=9
        assert all(q+s==t and t>0 for q,s,t in records)
        (out/'perf.csv').write_text('\n'.join((s.out/'events.csv').read_text() for s in sessions))
        result['collection_scope']=scope_usage(out);assert result['collection_scope']['passed']
        full=[r for r in frames if r['full_interval']]
        assert full and sum(r['valid'] for r in full)/len(full)>=.9
        if pending is not None:
            assert application.returncode==0
            censor_ticket(control,pending,None,censored,elapsed(),'LC_completed_during_RF_observation')
            pending=None
        assert pending is None,'Application ended during unresolved RF ticket'
        epochs=control.s3.epochs;complete=[e for e in epochs if len(e['fit'])==10]
        if case.get('real_BE'):
            BE_start=next(e['seconds'] for e in driver.events if e['kind']=='BE_start_requested')
            targeted=any(a['verified_seconds']>=BE_start for a in actions)
        elif case['mode']=='I':
            switch=next(e['seconds'] for e in driver.events if e['kind']=='qps_write')
            targeted=any(a['iie_branch'] and a['verified_seconds']>=switch for a in actions)
        else:
            pressure=next(e['seconds'] for e in driver.events if e['kind']=='pressure_ready')
            targeted=any(r['sample_begin']>=pressure for r in rf_results)
        last_fit=epochs[-1]['fit_end'] if epochs and len(epochs[-1]['fit'])==10 else None
        final_resumed=sum(1 for row in frames if last_fit is not None and row['begin_seconds']>=last_fit
            and .8<=row['interval_seconds']<=1.5 and row.get('joint',{}).get('policy',{}).get('phase')=='active'
            and row['joint']['policy']['ready'])
        covered=bool(targeted and actions and complete and final_resumed>=3)
        result.update(passed=True,measurement_records=len(records),record_delta=len(records)-case['expected_records'],
            p99_ns=sorted(t for q,s,t in records)[math.ceil(.99*len(records))-1],all_latency_identities=True,
            complete_frames=len(full),valid_frames=sum(r['valid'] for r in full),
            RF_calls=len(rf_results),RF_observation_segments=sum(s.kind=='rf' for s in sessions),terminal_censored_decisions=len(censored),actions=len(actions),complete_learning_epochs=len(complete),
            resumed_one_second_ready_samples=resumed,final_epoch_resumed_one_second_ready_samples=final_resumed,required_trigger_covered=targeted,
            counter_triggered_closedloop_qualified=covered,formal_evaluation=True)
    except Exception as error:result['error']=repr(error)
    finally:
        try:stop_current()
        except Exception as error:result['cleanup_perf_error']=repr(error);result['passed']=False
        if driver.thread.ident is not None:
            try:driver.stop()
            except Exception as error:result['cleanup_driver_error']=repr(error);result['passed']=False
        if application and application.poll() is None:
            os.killpg(application.pid,signal.SIGTERM)
            try:application.wait(timeout=5)
            except subprocess.TimeoutExpired:os.killpg(application.pid,signal.SIGKILL);application.wait(timeout=5)
        trace.close();result['duration_seconds']=elapsed()
        result['owned_processes_exited']=all(s.process.poll() is not None for s in sessions) and all(c.poll() is not None for c in driver.children) and (application is None or application.poll() is not None)
        result['passed'] &= result['owned_processes_exited']
        save(out/'reports.json',reports);save(out/'actions.json',actions);save(out/'decisions.json',decisions)
        save(out/'RF_results.json',rf_results);save(out/'terminal_censored_decisions.json',censored);save(out/'policy.json',control.snapshot());save(out/'thread_cpu_observations.json',telemetry)
        save(out/'sessions.json',[dict(kind=s.kind,interval_ms=s.interval_ms,folder=s.out.name,events=s.events,launch_return_seconds=s.launch_return-start) for s in sessions])
        save(out/'result.json',result)
    print(__import__('json').dumps(result,indent=2),flush=True)
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
