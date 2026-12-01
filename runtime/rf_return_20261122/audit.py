"""Independent physical placement, scalar/NumPy signals, genuine RF and raw audits."""
import argparse,importlib.util,json,random,re
from collections import Counter,deque
from pathlib import Path
import numpy as np
from design import APP_NAME,HERE,ROOT,read,save,sha,cases,parameters
def module(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
REF=module('_svm_ondemand_independent',HERE/'reference.py')
PHYS=module('_typed_physical_scalar',ROOT/'eie_validate_20261109/audit_batch.py')
equal=REF.equal
def group_pids(cat,cos=3):
    tail=cat.split('PID association information:')[1]
    line=re.search(rf'COS{cos} =>([^\n]*)',tail)[1]
    return set(map(int,re.findall(r'\d+',line)))
def readback(r,cores,ways,layout):
    assert REF.cpus(r['resources']['cpuset'])==set(range(cores))
    assert r['resources']['memory_limit']==16*1024**3 and r['resources']['cpu_quota']==0 and r['numa']=='0'
    assert REF.cpus(r['BE']['resources']['CpusetCpus'])==set(range(cores,10)) and r['BE']['labels'].get('lias.typed_source')
    mask=((1<<ways)-1)<<(20-ways);other=((1<<20)-1)^mask;assert mask&other==0
    first=r['CAT'].split('L3CA COS definitions for Socket 1:')[0]
    for cos,value in [(1,mask),(2,other)]:assert int(re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)',first)[1],16)==value
    for c in range(10):assert re.search(rf'Core {c},[^\n]*=> COS{1 if c<cores else 2}\b',r['CAT'])
    if layout=='shared8':
        pressure=int(re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',first)[1],16)
        assert pressure==0xff000 and (pressure&mask).bit_count()==8 and (mask&~pressure).bit_count()==ways-8

def audit(root,local=False,live=None):
    if live is not None:local=not live
    p=read(root/'protocol.json');assert p['cases']==cases(p['phase']);frozen=read(root/'manifest.json')['source_identities']
    for n,h in frozen['new_sources'].items():assert sha(HERE/n)==h==sha(root/'source_snapshot'/n)
    assert read(root/'batch_summary.json')['all_passed'] and read(root/'final_state_audit.json')['passed']
    from rf_inference import FrozenRF
    model=FrozenRF(root/'source_snapshot/models'/APP_NAME/'rf_arrays.npz')
    if not local:
        from support import identities
        assert frozen==identities()
    assert read(root/'manifest.json')['calibration']['tau']==read(root/'protocol.json')['tau']
    records=[]
    for c in p['cases']:
        d=root/c['id'];r=read(d/'summary.json');pc=parameters(c);assert r['case']==c and r['status']=='passed' and all(r['checks'].values()) and r['failure'] is None
        assert read(d/'effective_protocol.json')==pc
        raw=np.fromfile(d/'captured/lats.bin',dtype=np.uint64).reshape(-1,3)
        assert len(raw)==r['requests'] and abs(len(raw)-c['expected_requests'])<=9 and sha(d/'captured/lats.bin')==r['latency_sha256']
        assert equal(float(np.percentile(raw[:,2],99))/1e6,r['pooled_p99_ms'])
        reports=read(d/'reports.json');assert REF.CLOCK.inspect_latencies(raw,r['LC_exit_seconds'],reports)==r['clock_integrity']
        assert reports==[json.loads(x) for x in (d/'report_samples.jsonl').read_text().splitlines()]
        fs=[json.loads(x) for x in (d/'frames.jsonl').read_text().splitlines()]
        assert [f['stream_frame_id'] for f in fs]==list(range(len(fs)))
        base,nf=REF.COMMON.formula_audit(fs,pc);assert equal(base,r['baseline'])
        actions=read(d/'actions.json');assert equal(actions,r['actions']);snapshot=read(d/'policy_parameters.json');assert snapshot==r['policy_parameters'] and snapshot['mode']==c['mode']
        decisions=[json.loads(x) for x in (d/'decisions.jsonl').read_text().splitlines()]
        if c['stage']=='physics':
            assert not r['RF_predictions'] and not decisions and not any('joint' in f for f in fs)
            adapted=[]
            for f in fs:
                v=dict(f)
                if 'iie_observer' in f:
                    assert f['iie_observer']['role']=='fixed-tau diagnostic only;use joint.policy and allocation for active state'
                    v['iie_observer']={**f['iie_observer'],'role':'fixed-resource observer;no S3 action/threshold update executed'}
                adapted.append(v)
            bank,ns=PHYS.replay(adapted,pc,read(root/'protocol.json')['tau']);assert equal(bank,snapshot['eie_bank']) and not snapshot['active_iie']['epochs']
            assert len(actions)==int(c['technical_probe'])
            if actions:assert actions[0]['action_role']=='technical_resource_qualification' and actions[0]['to_cores']==6 and actions[0]['to_ways']==12
        else:
            bank,s3,ns=REF.replay(fs,actions,pc,read(root/'protocol.json')['tau'],c['mode'])
            assert equal(bank,snapshot['eie_bank']) and equal(s3,snapshot['active_iie'])
            assert snapshot['pending'] is None and not snapshot['rf_history']
            if c['mode']=='B':assert not snapshot['active_iie']['epochs'] and snapshot['active_iie']['tau']==read(root/'protocol.json')['tau'] and not any(q['iie_branch'] for q in decisions)
            if c['mode']=='I':assert not r['RF_predictions'] and not any(q['needs_rf'] or q['eie_branch'] for q in decisions) and all(q['to_ways']==8 for q in actions)
            if c['mode'] in ['I','C']:assert len(snapshot['active_iie']['epochs'])==len(actions)
            triggers={f['joint']['ticket']['id']:f for f in fs if f.get('joint',{}).get('ticket') is not None}
            assert len(triggers)==len(decisions)
            for dec in decisions:
                f=triggers[dec['id']];assert all(equal(dec[k],v) for k,v in f['joint']['ticket'].items())
                if dec.get('cancelled_at_application_end'):continue
                cpu=1 if dec['iie_branch'] else 0;ways=0
                if dec['needs_rf']:
                    rf=dec['RF'];adopted=rf['prediction']
                    assert dec['raw_rf']==dec['resolved_rf']==adopted and dec['rf0_fallback_used'] is False
                    cpu=max(cpu,1 if dec['growth']<1 else 2) if adopted==1 else cpu
                    ways=(2 if dec['growth']<1 else 4) if adopted in [2,3] else 0
                    assert f['observed_seconds']<=rf['sample_begin_seconds']<rf['sample_end_seconds']<=rf['returned_seconds']<=dec['resolved_seconds']
                assert dec['to_cores']==min(6,dec['from_cores']+cpu) and dec['to_ways']==min(12,dec['from_ways']+ways)
            assert equal([x['RF'] for x in decisions if x.get('RF') is not None],r['RF_predictions'])
            for a in actions:
                assert a['action_role']=='counter_triggered' and a['verified'] and a['trigger_end_seconds']<=a['start_seconds']<=a['verified_seconds']<=r['LC_exit_seconds']
                assert any(all(equal(a[k],v) for k,v in dec.items()) for dec in decisions if dec['id']==a['id'])
        readback(read(d/'initial_readback.json'),c['cores'],c['ways'],c['layout'])
        for i,a in enumerate(actions,1):
            rb=read(d/f'action_{i:02d}_readback.json');readback(rb,a['to_cores'],a['to_ways'],c['layout'])
            if c['external']=='cache':
                if r['pressure_ready_seconds']<=a['verified_seconds']<r['pressure_stop_seconds']:
                    assert set(read(d/'pressure_PID_COS3.json')['pids'])<=group_pids(rb['CAT'])
                mask=int(re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',rb['CAT'])[1],16)
                assert mask==(0xff000 if c['layout']=='shared8' else 0x000ff) and mask.bit_count()==8
        features=read(d/'manifest.json')['RF_features_order']
        for rf in r['RF_predictions']:
            selected=[f for f in fs if f['kind']=='rf' and equal(f['begin_seconds'],rf['sample_begin_seconds']) and equal(f['end_seconds'],rf['sample_end_seconds'])]
            assert len(selected)==1 and selected[0]['valid'] and selected[0]['full_interval']
            vector=[round(selected[0]['events'][e]['count']) for e in features];assert vector==rf['input_vector'] and rf['features']==features
            pred,decision,votes=model.infer([vector]);assert int(pred[0])==rf['prediction']
            assert np.allclose(decision[0],rf['probabilities'],rtol=1e-10,atol=1e-10) and votes[0].tolist()==rf['votes']
        raw_count=REF.raw_sessions(d,fs,read(d/'sessions.json'),pc)
        imc=read(d/'imc_frames.json');raw_count+=REF.raw_sessions(d,imc,[read(d/'imc_session.json')],{**pc,'minimum_runtime_percent':90.})
        units=read(d/'imc_000/units.json');assert all(float(v['scale'])==6.103515625e-05 and v['unit']=='MiB' for v in units['events'].values())
        if c['external'] not in ['none','cpu']:
            worker=read(d/'worker_frames.json');raw_count+=REF.raw_sessions(d,worker,[read(d/'worker_session.json')],pc)
        events=read(d/'driver_events.json');expected=[(e['kind'],e['seconds'],e['qps']) for e in c['events']]
        assert [(e['kind'],e['scheduled_roi_seconds'],e['requested_qps']) for e in events]==expected
        assert r['UCL_ready_seconds']<min(e['start_seconds'] for e in events)
        assert all(e['start_seconds']-e['roi_seconds']-e['scheduled_roi_seconds']<=pc['maximum_driver_start_lateness_seconds'] for e in events)
        if c['external']!='none':
            ready=read(d/'stress_ready.json');info=ready['inspect'];assert info['Config']['Labels'].get('lias.typed_pressure') and info['State']['Running'] and not info['State']['OOMKilled']
            assert info['HostConfig']['CpusetCpus']==pc['source_spec']['stressors'][c['external']]['cpuset'] and info['HostConfig']['CpusetMems']=='0' and info['HostConfig']['Memory']==2*1024**3
            assert ready['seconds']==r['pressure_ready_seconds']
            clean=read(d/'pressure_cleanup.json');assert clean['planned_stop'] and clean['live_before_our_stop'] and clean['restored'] and not clean['oom_killed']
            if c['external']=='cache':
                assert set(read(d/'pressure_PID_COS3.json')['pids'])<=group_pids(ready['CAT'])
                mask=int(re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',ready['CAT'])[1],16)
                assert mask==(0xff000 if c['layout']=='shared8' else 0x000ff) and mask.bit_count()==8
        assert all(r['restoration']['files'].values()) and all(v for k,v in r['restoration'].items() if k!='files')
        records.append(dict(case=c['id'],requests=len(raw),formula_frames=nf,observations=ns,raw_perf_frames=raw_count,RF_calls=r['RF_calls'],
            counter_actions=sum(a['action_role']=='counter_triggered' for a in actions),technical_actions=sum(a['action_role']!='counter_triggered' for a in actions)))
    return dict(passed=True,runs=records,totals={k:sum(v[k] for v in records) for k in records[0] if k!='case'},
        scope='Independent placement and raw perf/clock/formula/causal C route/model/step/actuation audit. Physics excludesRF/virtual policy actions;technical smoke separately labelled. No source correctness or benefit assumed.')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--out',type=Path,required=True);p.add_argument('--local',action='store_true');a=p.parse_args()
    assert not a.out.exists();v=audit(a.root.resolve(),a.local);save(a.out,v);print(json.dumps({'passed':True,**v['totals']}))
