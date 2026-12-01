"""Independent NumPy/legacy scalar replay,RF vectors,actuation and raw-clock audit."""
import argparse,importlib.util,json,math,random,re
from collections import Counter,deque
from pathlib import Path
import numpy as np
import math
from design import HERE,ROOT,TAU,read,save,sha,cases,parameters

def module(name,path):
    s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
COMMON=module('_joint_independent_formula',TAU/'audit_batch.py')
CAND=module('_joint_frozen_scalar',ROOT/'eie_screen_20261106/screen.py')
CLOCK=module('_joint_raw_clock',ROOT/'iie_policy_20261104_v2/clock_guard.py')
equal=COMMON.equal


def cpus(text):
    out=set()
    for part in text.split(','):
        ends=list(map(int,part.split('-')));out.update(range(ends[0],ends[-1]+1))
    return out

def readback(r,cores,ways,shared):
    assert cpus(r['resources']['cpuset'])==set(range(cores))
    assert r['resources']['memory_limit']==16*1024**3 and r['resources']['cpu_quota']==0 and r['numa']=='0'
    w=r['BE'];assert cpus(w['resources']['CpusetCpus'])==set(range(cores,10))
    assert w['labels'].get('lias.bic_system')
    mask=((1<<ways)-1)<<(20-ways);other=mask if shared else ((1<<20)-1)^mask
    first=r['CAT'].split('L3CA COS definitions for Socket 1:')[0]
    for cos,expected in [(1,mask),(2,other)]:assert int(re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)',first)[1],16)==expected
    for c in range(10):assert re.search(rf'Core {c},[^\n]*=> COS{1 if c<cores else 2}\b',r['CAT'])
    if not shared:assert (mask&other)==0 and (mask|other)==(1<<20)-1


def replay(fs,actions,p,tau,mode):
    small=p['source_spec']['candidate_features']
    detectors={'original10':CAND.Candidate(p['eie_features']),
               'original10_per_instruction':CAND.Candidate(p['eie_features'],'instructions'),
               'stall2_native':CAND.Candidate(small),
               'stall2_per_instruction':CAND.Candidate(small,'instructions')}
    fixed_count=0;fixed_previous=False;fixed_last=None;serial=None
    current_tau=tau;epoch=None;epochs=[];count=0;last=None;action_index=0;previous={};observed=0
    base=None
    for f in fs:
        if 'signals' not in f:continue
        if f['signals'].get('baseline') is not None:base=f['signals']['baseline']
        reset=f['controller_reset_serial']!=serial
        if reset:
            for d in detectors.values():d.streak=0;d.previous=False;d.last_end=None
            fixed_count=0;fixed_previous=False;fixed_last=None;count=0;last=None;serial=f['controller_reset_serial']
        while action_index<len(actions) and actions[action_index]['verified_seconds']<=f['observed_seconds']:
            a=actions[action_index]
            if mode in ['I','C']:
                epoch=dict(action_id=a['id'],verified_seconds=a['verified_seconds'],from_cores=a['from_cores'],to_cores=a['to_cores'],
                           from_ways=a['from_ways'],to_ways=a['to_ways'],tau_before=current_tau,fit=[],candidate_tau=None,
                           fit_end=None,fit_observed=None,tau_updates=[],cause=a['action_role'])
                epochs.append(epoch)
            action_index+=1;count=0;last=None
        frame=dict(rates=f['rates'],valid=f['valid'],begin=f['begin_seconds'],end=f['end_seconds'])
        channels={k:d.update(frame) for k,d in detectors.items()};assert equal(channels,f['source_detectors'])
        c=f['signals'];fixed_ready=bool(c.get('ucl_ready')) and f['valid']
        if fixed_last is not None and f['begin_seconds']-fixed_last>.05:fixed_count=0;fixed_previous=False
        above=bool(fixed_ready and c['iie']>tau);fixed_count=fixed_count+1 if above else 0;alarm=bool(fixed_ready and fixed_count>=3)
        diagnostic=dict(ready=fixed_ready,value=c.get('iie'),threshold=tau,above=above,streak=fixed_count,alarm=alarm,new_alarm=alarm and not fixed_previous,
                        role='fixed-tau diagnostic only;use joint.policy and allocation for active state')
        assert equal(diagnostic,f['iie_observer']);fixed_previous=alarm;fixed_last=f['end_seconds'] if f['valid'] else None
        old=current_tau;phase='initial';ready=False;member=False;kind=None
        good=f['valid'] and c.get('state')=='observed';value=c.get('iie') if good else None
        if not good:count=0;last=None;phase='invalid' if c.get('state')=='invalid' else 'initial'
        else:
            if last is not None and f['begin_seconds']-last>.05:count=0
            last=f['end_seconds']
            if epoch is None:phase='pre_action';ready=bool(c['ucl_ready'])
            elif f['begin_seconds']<epoch['verified_seconds']:phase='boundary'
            elif len(epoch['fit'])<10:
                phase='learning';member=True
                epoch['fit'].append(dict(frame_id=f['stream_frame_id'],begin=f['begin_seconds'],end=f['end_seconds'],value=value))
                if len(epoch['fit'])==10:
                    target=float(np.quantile([x['value'] for x in epoch['fit']],.95))
                    epoch.update(candidate_tau=target,fit_end=f['end_seconds'],fit_observed=f['observed_seconds'])
                    current_tau=.5*old+.5*target;kind='fit_initial_smooth'
                    epoch['tau_updates'].append(dict(frame_id=f['stream_frame_id'],before=old,candidate=target,after=current_tau,kind=kind))
            else:phase='active';ready=True
        above=bool(ready and value>old);count=min(3,count+1) if above else 0;alarm=bool(ready and count>=3)
        state=True if alarm else False if ready and not above else None
        e=channels['original10'];a=channels['stall2_per_instruction'];rf=ii=False;reason='none'
        if mode=='B':rf=bool(e.get('alarm') or a.get('alarm'));reason='aux_confirmed' if a.get('alarm') else 'original_EIE_only' if rf else 'none'
        elif mode=='I':ii=state is True;reason='internal_only' if ii else 'none'
        elif a.get('alarm'):rf=True;ii=state is True;reason='aux_confirmed'
        elif e.get('alarm') and state is False:rf=True;reason='original_without_confirmed_internal'
        elif e.get('alarm') and state is True:ii=True;reason='original_deferred_internal_priority'
        elif state is True:ii=True;reason='internal_only'
        elif e.get('alarm'):reason='original_pending_internal'
        block=epoch['verified_seconds'] if epoch else -1.
        rf=bool(rf and (e.get('ready') or a.get('ready')) and f['begin_seconds']>=block)
        ii=bool(ii and f['begin_seconds']>=block)
        cores=actions[action_index-1]['to_cores'] if action_index else 3;ways=actions[action_index-1]['to_ways'] if action_index else 8
        needs=rf and (cores<6 or ways<12);ticket_expected=needs or ii and cores<6
        ticket=f['joint']['ticket'];assert (ticket is not None)==bool(ticket_expected)
        trigger='original10' if e.get('alarm') else 'stall2_per_instruction';score=e.get('value');prev=previous.get('original10')
        growth=(score-prev)/prev if score is not None and prev is not None and prev>0 else 0.
        if ticket is not None:
            for k,v in dict(eie_branch=rf,iie_branch=ii,needs_rf=bool(needs),reason=reason,from_cores=cores,from_ways=ways,
                            threshold=old,iie=value,growth=growth,trigger_channel=trigger,triggering_value=channels[trigger].get('value'),growth_source='original10',growth_value=score).items():assert equal(ticket[k],v),(f['stream_frame_id'],k)
            assert ticket['action_role']=='counter_triggered'
        elif ready and phase=='active':
            current_tau=.5*old+.5*epoch['candidate_tau'];kind='future_smooth'
            epoch['tau_updates'].append(dict(frame_id=f['stream_frame_id'],before=old,candidate=epoch['candidate_tau'],after=current_tau,kind=kind))
        policy=dict(value=value,threshold=old,ready=ready,phase=phase,fit_member=member,above=above,streak=count,alarm=alarm,
                    state=state,tau_after=current_tau,tau_update_kind=kind)
        assert equal(policy,f['joint']['policy']),(f['stream_frame_id'],policy,f['joint']['policy'])
        assert (f['joint']['reason'],f['joint']['rf_requested'],f['joint']['iie_requested'])==(reason,rf,ii)
        for name in ['original10','stall2_per_instruction']:
            if channels[name].get('state')=='observed':previous[name]=channels[name]['value']
        observed+=1
    # Include verified terminal actions even when no subsequent signal frame exists.
    while action_index<len(actions):
        a=actions[action_index]
        assert not any('signals' in f and f['observed_seconds']>=a['verified_seconds'] for f in fs)
        epoch=dict(action_id=a['id'],verified_seconds=a['verified_seconds'],from_cores=a['from_cores'],to_cores=a['to_cores'],
            from_ways=a['from_ways'],to_ways=a['to_ways'],tau_before=current_tau,fit=[],candidate_tau=None,fit_end=None,fit_observed=None,tau_updates=[],cause=a['action_role'])
        if mode in ['I','C']:epochs.append(epoch)
        action_index+=1
    assert action_index==len(actions)
    snapshot={k:dict(baseline=d.base,instruction_anchor=float(d.anchor) if d.anchor is not None else None,features=d.features,denominator=d.denominator) for k,d in detectors.items()}
    return snapshot,dict(tau0=tau,tau=current_tau,baseline=base,epochs=epochs),observed


def raw_sessions(d,fs,sessions,p):
    """Parse original semicolon perf records independently of PerfFrames."""
    count=0
    keys=['perf_seconds','interval_seconds','valid','events','rates','kind','segment','begin_seconds','end_seconds','perf_valid','full_interval']
    for s in sessions:
        expected=[f for f in fs if f['kind']==s['kind'] and f['segment']==s['index']]
        assert expected
        events=list(expected[0]['events']);pending={};last=0.;parsed=[]
        for line in (d/Path(s['folder']).name/'events.txt').read_text().splitlines():
            fields=line.split(';')
            if len(fields)<6 or line.startswith('#'):continue
            try:t=float(fields[0])
            except ValueError:continue
            event=fields[3].strip()
            if event not in events:continue
            try:
                value,runtime=float(fields[1]),float(fields[5])
                good=math.isfinite(value) and value>=0 and runtime>=p['minimum_runtime_percent']
            except ValueError:value=runtime=None;good=False
            bucket=pending.setdefault(t,{})
            bucket[event]=dict(count=value,runtime_percent=runtime,valid=good)
            if set(bucket)==set(events):
                dt=t-last;valid=dt>0 and all(v['valid'] for v in bucket.values())
                scale=s['interval_ms']/1000
                full=.8*scale<=dt<=1.5*scale
                parsed.append(dict(perf_seconds=t,interval_seconds=dt,valid=valid and full,events=bucket,
                    rates={n:bucket[n]['count']/dt for n in events} if valid else None,
                    kind=s['kind'],segment=s['index'],end_seconds=s['started_seconds']+t,
                    begin_seconds=s['started_seconds']+t-dt,perf_valid=valid,full_interval=full))
                last=t;del pending[t]
        assert equal(parsed,[{k:f[k] for k in keys} for f in expected]),(d.name,s['kind'],s['index'])
        count+=len(parsed)
    return count

