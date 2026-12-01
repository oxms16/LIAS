"""Independent raw30->22/10 reconstruction, unchanged formula replay and physical audit."""
import argparse
import importlib.util
import json
import re
from pathlib import Path
import numpy as np
from design import HERE,ROOT,SOURCES,FEATURES,read,save,sha,cases,parameters,main_features,joint_features,label_frame
from reference import equal,raw_session,readback,cpus,evidence_again,formula_audit,replay
from svm_inference import FrozenSVM


def readlines(p):return [json.loads(s) for s in p.read_text(encoding='utf-8').splitlines()]
def audit(root,live=False):
    cfg=read(root/'protocol.json');selected=cases(cfg['phase'])
    assert cfg==dict(phase=cfg['phase'],parameters=parameters(),cases=selected)
    frozen=read(root/'manifest.json')['source_identities']
    assert set(frozen['new_sources'])==set(SOURCES)
    for n,h in frozen['new_sources'].items():assert sha(HERE/n)==sha(root/'source_snapshot'/n)==h
    assert read(root/'batch_summary.json')['all_passed'] and read(root/'final_state_audit.json')['passed']
    assert read(root/'state_before.json')==read(root/'final_state_audit.json')['after']
    pmu=read(root/'pmu_restoration.json');assert pmu['restored'] and pmu['before']==pmu['after']==read(root/'state_before.json')['cpu_pmu_mux_interval_ms']
    assert int(read(root/'pmu_before.json')['target'])==parameters()['source_spec']['pmu_mux_interval_ms']
    if live:
        from support import identities
        assert identities()==frozen
    loader=importlib.util.spec_from_file_location('_mixed_raw_clock',ROOT/'iie_policy_20261104_v2/clock_guard.py')
    clock=importlib.util.module_from_spec(loader);loader.loader.exec_module(clock)
    model=FrozenSVM();totals=dict(requests=0,diagnostic_SVM_samples=0,formula_frames=0,raw_perf_frames=0,actual_alarm_calls=0,actions=0);records=[];owners=set()
    for c in selected:
        d=root/c['id'];p=parameters(c);r=read(d/'summary.json');manifest=read(d/'manifest.json')
        assert r['status']=='passed' and r['case']==c and read(d/'case.json')==c and read(d/'effective_protocol.json')==p
        assert r['failure'] is None and not r['cleanup_errors'] and all(r['checks'].values())
        assert manifest['owner'] not in owners;owners.add(manifest['owner'])
        assert manifest['source_identities']==frozen and manifest['model_sha256']==r['model_sha256']==read(HERE/'model_identity.json')['model_sha256']
        assert manifest['features']==FEATURES and manifest['main_features']==main_features() and manifest['joint_features']==joint_features()
        assert r['actual_alarm_classifier_calls']==0 and not read(d/'actions.json') and not r['actions']
        readback(read(d/'initial_readback.json'),c);readback(read(d/'final_readback.json'),c)
        assert int(read(d/'pmu_initial.json')['interval_ms'])==int(read(d/'pmu_final.json')['interval_ms'])==p['source_spec']['pmu_mux_interval_ms']
        assert int(read(d/'initial_qps.json')['payload'])==int(read(d/'final_qps.json')['payload'])==600
        assert int((d/'captured/RPS_NOW').read_text())==600
        launch=read(d/'LC_launch.json');env={launch[i+1].split('=',1)[0]:launch[i+1].split('=',1)[1] for i in range(len(launch)-1) if launch[i]=='--env'}
        assert (int(env['TBENCH_QPS']),int(env['TBENCH_MAXREQS']),int(env['TBENCH_WARMUPREQS']),int(env['TBENCH_RANDSEED']))==(600,c['expected_requests'],9000,c['seed'])
        raw=np.fromfile(d/'captured/lats.bin',dtype=np.uint64).reshape(-1,3)
        assert len(raw)==r['requests'] and abs(len(raw)-c['expected_requests'])<=9
        assert sha(d/'captured/lats.bin')==r['latency_sha256']!=sha(d/'original_app_files/lats.bin')
        assert equal(float(np.percentile(raw[:,2],99))/1e6,r['pooled_p99_ms'])
        reports=read(d/'reports.json');assert reports==readlines(d/'report_samples.jsonl')
        assert clock.inspect_latencies(raw,r['LC_exit_seconds'],reports)==r['clock_integrity'] and r['clock_integrity']['passed']
        events=read(d/'driver_events.json')
        assert [(e['kind'],e['role'],e['scheduled_roi_seconds'],e['requested_qps']) for e in events]==[(e['kind'],e['role'],e['seconds'],e['qps']) for e in c['events']]
        assert r['UCL_ready_seconds']<min(e['start_seconds'] for e in events)
        for event in events:
            assert 0<=event['start_seconds']-event['roi_seconds']-event['scheduled_roi_seconds']<=p['maximum_driver_start_lateness_seconds']
            assert event['start_seconds']<=event['observed_seconds']<=r['LC_exit_seconds']
            if event['kind']=='qps':assert event['write_method']=='atomic_replace'
        js=readlines(d/'joint_frames.jsonl');fs=readlines(d/'frames.jsonl');rs=read(d/'rf_frames.json');sessions=read(d/'sessions.json')
        assert len(sessions)==1 and sessions[0]['kind']=='joint'
        assert len(js)==len(fs)==len(rs) and [f['stream_frame_id'] for f in js]==list(range(len(js)))
        assert all(set(f['events'])==set(joint_features()) for f in js)
        raw_count=raw_session(d,sessions[0],js,p)
        for j,mf,rf in zip(js,fs,rs):
            for f,names,kind in [(mf,main_features(),'main'),(rf,FEATURES,'rf')]:
                assert f['kind']==kind and list(f['events'])==names and f['stream_frame_id']==j['stream_frame_id']
                assert f['events']=={k:j['events'][k] for k in names}
                for key in ['begin_seconds','end_seconds','observed_seconds','interval_seconds','perf_seconds','full_interval']:assert f[key]==j[key]
                valid=all(j['events'][name]['valid'] for name in names)
                assert f['perf_valid']==valid and f['valid']==(valid and j['full_interval'])
                expect_rates={name:j['events'][name]['count']/j['interval_seconds'] for name in names} if valid else {}
                assert equal(f['rates'],expect_rates)
            assert mf['eligible_roi']==(mf['begin_seconds']>=r['roi_seconds']+1)
            assert ('signals' in mf)==mf['eligible_roi']
        baseline,nf=formula_audit(fs,p);assert equal(baseline,r['baseline'])
        snapshot,nd=replay(fs,p,r['tau']);assert equal(snapshot,r['policy_parameters']) and equal(snapshot,read(d/'policy_parameters.json'))
        previous=False;permissions=0
        for f in fs:
            if 'signals' not in f:continue
            e=f['source_detectors']['original10'];a=f['source_detectors']['stall2_per_instruction'];i=f['iie_observer']
            state=True if i['alarm'] else False if i['ready'] and not i['above'] else None
            if a.get('alarm'):allow,internal,reason=True,state is True,'aux_confirmed'
            elif e.get('alarm') and state is False:allow,internal,reason=True,False,'original_without_confirmed_internal'
            elif e.get('alarm') and state is True:allow,internal,reason=False,True,'original_deferred_internal_priority'
            elif state is True:allow,internal,reason=False,True,'internal_only'
            else:allow,internal,reason=False,False,'original_pending_internal' if e.get('alarm') else 'none'
            allow=bool(allow and (e.get('ready',False) or a.get('ready',False)))
            actual=f['shadow']
            assert actual['iie_state']==state and actual['would_request_classifier']==allow and actual['would_request_iie_cpu']==internal and actual['reason']==reason
            assert actual['new_request_edge']==(allow and not previous);previous=allow;permissions+=int(allow)
            assert actual['actual_alarm_classifier_call'] is actual['actual_resource_action'] is None
        assert permissions==r['shadow_request_frames']
        predictions=read(d/'predictions.json');assert predictions==readlines(d/'predictions.jsonl')
        eligible=[f for f in rs if f['valid'] and f['begin_seconds']>=r['roi_seconds']+1]
        assert len(predictions)==len(eligible)==r['RF_samples']
        vectors=[[round(f['events'][name]['count']) for name in FEATURES] for f in eligible]
        pred,decision,votes=model.infer(vectors)
        for row,f,vector,y,dec,vote in zip(predictions,eligible,vectors,pred,decision,votes):
            assert row['frame_id']==f['stream_frame_id'] and row['input_vector']==f['input_vector']==vector
            assert row['prediction']==f['prediction']==int(y) and equal(row['decision'],dec.tolist()) and row['votes']==vote.tolist()
            assert row['allocation']==dict(cores=3,ways=8) and row['actual_alarm_classifier_call'] is None
            truth=label_frame(row,c,r['roi_seconds'],r['pressure_ready_seconds'],r['pressure_stop_seconds'],events)
            assert {k:row[k] for k in truth}==truth
        assert all(f['input_vector'] is None and f['prediction'] is None for f in rs if f not in eligible)
        imc=read(d/'imc_frames.json');raw_count+=raw_session(d,read(d/'imc_session.json'),imc,p,90.)
        units=read(d/'imc_000/units.json');assert all(float(v['scale'])==6.103515625e-05 and v['unit']=='MiB' for v in units['events'].values())
        worker=read(d/'worker_frames.json')
        if c['external'] not in ['none','cpu']:raw_count+=raw_session(d,read(d/'worker_session.json'),worker,p)
        samples=readlines(d/'resource_samples.jsonl')
        for sample in samples:
            for task in sample['LC']:assert cpus(task['allowed_cpus'])=={0,1,2}
            for task in sample['pressure']:assert cpus(task['allowed_cpus'])==cpus(p['source_spec']['stressors'][c['external']]['cpuset'])
        at=r['pressure_ready_seconds'] if r['pressure_ready_seconds'] is not None else r['roi_seconds']+90
        diagnostic=evidence_again(reports,imc,worker,samples,at)
        assert r['pressure_evidence']==read(d/'pressure_evidence.json')
        assert equal(diagnostic,{k:r['pressure_evidence'][k] for k in diagnostic})
        clean=read(d/'pressure_cleanup.json');assert clean['restored']
        if c['external']!='none':
            assert clean['planned_stop'] and clean['live_before_our_stop'] and not clean['oom_killed']
            ready=read(d/'stress_ready.json');stop=read(d/'stress_stop.json');assert ready['seconds']==r['pressure_ready_seconds'] and stop['seconds']==r['pressure_stop_seconds']
            assert ready['inspect']['State']['Running'] and not stop['inspect']['State']['Running']
            assert ready['inspect']['HostConfig']['CpusetCpus']==p['source_spec']['stressors'][c['external']]['cpuset']
            assert ready['inspect']['HostConfig']['CpusetMems']=='0' and ready['inspect']['HostConfig']['Memory']==2*1024**3
            mid=read(d/'pressure_mid_readback.json');readback(mid,c);assert mid['pressure_inspect']['State']['Running']
            if c['external']=='cache':
                pidset=set(read(d/'pressure_PID_COS3.json')['pids']);assert pidset
                for cat in [ready['CAT'],mid['CAT']]:
                    line=re.search(r'COS3 =>([^\n]*)',cat.split('PID association information:')[1])[1]
                    assert pidset<=set(map(int,re.findall(r'\d+',line)))
        stats=read(d/'reporter_stats.json');assert stats['error'] is None and stats['independent_from_control'] and stats['maximum_poll_gap_seconds']<=p['maximum_report_poll_gap_seconds']
        assert all(r['restoration']['files'].values()) and all(v for k,v in r['restoration'].items() if k!='files')
        record=dict(case=c['id'],requests=len(raw),diagnostic_SVM_samples=len(predictions),formula_frames=nf,detector_frames=nd,raw_perf_frames=raw_count,actual_alarm_calls=0,actions=0)
        records.append(record)
        for key in totals:totals[key]+=record[key]
    return dict(passed=True,phase=cfg['phase'],totals=totals,runs=records,
        scope='Raw30 events, independent22/10 projections, frozen formula and portable SVM replay. Diagnostics/shadow routing only; no actual alarm calls/actions. Accuracy and latency not technical gates.')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--out',type=Path,required=True);p.add_argument('--live',action='store_true');a=p.parse_args()
    r=audit(a.root.resolve(),a.live);save(a.out,r);print(json.dumps(dict(passed=True,phase=r['phase'],totals=r['totals'])))
