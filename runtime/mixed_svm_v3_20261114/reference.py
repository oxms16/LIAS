"""Independent raw-perf reconstruction and frozen-tree prediction, no sklearn."""
import math
from collections import deque
import re
from pathlib import Path
import numpy as np
from design import HERE,read,sha,FEATURES
def equal(a,b):
    if isinstance(a,dict) and isinstance(b,dict):return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
    if isinstance(a,list) and isinstance(b,list):return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    if a is None or b is None or isinstance(a,bool) or isinstance(b,bool):return a==b
    if isinstance(a,(int,float)) and isinstance(b,(int,float)):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-10)
    return a==b
def raw_session(directory,session,frames,p,minimum_runtime=None):
    required=list(frames[0]['events']) if frames else [];groups={}
    for line in (directory/Path(session['folder']).name/'events.txt').read_text().splitlines():
        parts=line.split(';')
        if len(parts)<6 or parts[3].strip() not in required:continue
        at=float(parts[0]);event=parts[3].strip()
        try:count,rt=float(parts[1]),float(parts[5]);valid=math.isfinite(count) and count>=0 and rt>=(minimum_runtime if minimum_runtime is not None else p['minimum_runtime_percent'])
        except ValueError:count=rt=None;valid=False
        groups.setdefault(at,{})[event]=dict(count=count,runtime_percent=rt,valid=bool(valid))
    previous=0.
    for frame in frames:
        raw=groups[frame['perf_seconds']];dt=frame['perf_seconds']-previous;previous=frame['perf_seconds']
        good=dt>0 and all(v['valid'] for v in raw.values())
        assert set(raw)==set(required) and equal(raw,frame['events'])
        assert frame['perf_valid']==good and frame['valid']==(good and p['minimum_interval_seconds']<=dt<=p['maximum_interval_seconds'])
        assert equal(dt,frame['interval_seconds']) and equal(frame['end_seconds'],session['started_seconds']+frame['perf_seconds'])
        if good:assert equal(frame['rates'],{k:v['count']/dt for k,v in raw.items()})
    assert session['returncode'] in [0,130,-2]
    return len(frames)
def readback(r,c):
    assert cpus(r['resources']['cpuset'])==set(range(c['cores']))
    assert r['resources']['memory_limit']==16*1024**3 and r['resources']['cpu_quota']==0 and r['numa']=='0'
    assert cpus(r['BE']['resources']['CpusetCpus'])==set(range(c['cores'],10))
    first=r['CAT'].split('L3CA COS definitions for Socket 1:')[0]
    # Independent 20-way complement; do not import the actuator's partition code.
    lc_mask=((1<<c['ways'])-1)<<(20-c['ways']);be_mask=(1<<(20-c['ways']))-1
    assert lc_mask&be_mask==0 and lc_mask|be_mask==(1<<20)-1
    for cos,mask in [(1,lc_mask),(2,be_mask)]:assert int(re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)',first)[1],16)==mask
    for cpu in range(10):assert re.search(rf'Core {cpu},[^\n]*=> COS{1 if cpu<c["cores"] else 2}\b',r['CAT'])
    if c['external']=='cache':assert int(re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',first)[1],16)==0xff000
def cpus(value):
    result=set()
    for token in value.split(','):
        span=list(map(int,token.split('-')));result.update(range(span[0],span[-1]+1))
    return result

def evidence_again(reports,imc,worker,samples,at):
    windows=[(at-30,at-2),(at+2,at+30)];lat=[];memory=[]
    for begin,end in windows:
        values=[r['p99_ms'] for r in reports if begin<=r['observed_seconds']<=end]
        lat.append(dict(reports=len(values),median_P99_ms=float(np.median(values)) if values else None,
                        p95_period_P99_ms=float(np.quantile(values,.95)) if values else None))
        selected=[r for r in imc if r['valid'] and r['begin_seconds']>=begin and r['end_seconds']<=end]
        memory.append(float(np.mean([sum(r['rates'].values()) for r in selected])) if selected else None)
    selected=[r for r in worker if r['valid'] and r['begin_seconds']>=at+2 and r['end_seconds']<=at+30]
    def tasks(kind,begin,end):
        rows=[r for r in samples if begin<=r['observed_seconds']<=end]
        if len(rows)<2:return None
        observations={}
        for row in rows:
            for task in row[kind]:observations.setdefault((task['pid'],task['tid'],task['start_ticks']),[]).append(task)
        hz=rows[0]['ticks_per_second']
        return dict(sample_seconds=rows[-1]['observed_seconds']-rows[0]['observed_seconds'],
                    cpu_seconds=sum(v[-1]['cpu_ticks']-v[0]['cpu_ticks'] for v in observations.values())/hz,
                    sched_wait_seconds=sum(v[-1]['waiting_ns']-v[0]['waiting_ns'] for v in observations.values())/1e9,
                    allowed_cpus=sorted({t['allowed_cpus'] for row in rows for t in row[kind]}))
    return dict(at_seconds=at,LC_before=lat[0],LC_after=lat[1],
                LC_median_ratio=lat[1]['median_P99_ms']/lat[0]['median_P99_ms'] if lat[0]['median_P99_ms'] else None,
                LC_p95_ratio=lat[1]['p95_period_P99_ms']/lat[0]['p95_period_P99_ms'] if lat[0]['p95_period_P99_ms'] else None,
                IMC_before_MiB_per_second=memory[0],IMC_after_MiB_per_second=memory[1],
                worker_cache_misses_per_second=float(np.mean([r['rates']['cache-misses'] for r in selected])) if selected else None,
                pressure_tasks=tasks('pressure',at+2,at+30),LC_before_tasks=tasks('LC',at-30,at-2),LC_after_tasks=tasks('LC',at+2,at+30))

def formula_audit(frames, p):
    features = list(dict.fromkeys(p['eie_features']+p['iie_features']))
    history, baseline, window, z, count = [], None, deque(maxlen=p['ucl_window']), None, 0
    for f in frames:
        if 'signals' not in f:
            continue
        assert f['kind'] == 'main' and f['eligible_roi'] and not f['suppress_detector']
        s = f['signals']
        if not f['valid']:
            assert s['state'] == 'invalid'
            continue
        r = f['rates']
        if baseline is None:
            history.append([r[n] for n in features])
            if len(history) < p['baseline_frames']:
                assert s['state'] == 'fitting'
                continue
            baseline = dict(zip(features, np.mean(history, axis=0)))
            assert s['state'] == 'baseline_ready' and equal(s['baseline'], baseline)
            continue
        terms = {n: (r[n]-baseline[n])/max(baseline[n], p['floor_native_units_per_second']) for n in features}
        raw = float(np.mean([abs(terms[n]) for n in p['eie_features']]))
        z = raw if z is None else p['alpha']*raw+(1-p['alpha'])*z
        window.append(raw)
        ucl = float(np.mean(window)+p['ucl_L']*(np.std(window)+1e-6)*np.sqrt(p['alpha']/(2-p['alpha'])))
        assert s['state'] == 'observed' and s['ucl_ready'] == (len(window) == p['ucl_window'])
        assert equal(s['terms'], terms)
        assert all(equal(s[k], v) for k, v in [('raw_eie', raw), ('eie', z), ('ucl', ucl),
                                               ('iie', float(np.mean([terms[n] for n in p['iie_features']])) )])
        count += 1
    return baseline, count

def replay(frames,p,tau):
    features=p['eie_features'];small=p['source_spec']['candidate_features']
    settings={'original10':(features,None),'original10_per_instruction':(features,'instructions'),
              'stall2_native':(small,None),'stall2_per_instruction':(small,'instructions')}
    states={k:{'prefix':[],'base':None,'anchor':None,'window':deque(maxlen=20),'z':None,'streak':0,'previous':False,'last':None} for k in settings}
    k_iie=0;prev_iie=False;last_iie=None;observed=0
    for f in frames:
        if 'signals' not in f:
            assert 'source_detectors' not in f and 'iie_observer' not in f
            continue
        expected={}
        for name,(names,denom) in settings.items():
            s=states[name];r=f['rates']
            good=f['valid'] and all(np.isfinite(r[n]) and r[n]>=0 for n in names) and (denom is None or r[denom]>0)
            if not good:
                s.update(streak=0,previous=False,last=None);expected[name]={'state':'invalid','ready':False};continue
            if s['last'] is not None and f['begin_seconds']-s['last']>.05:s.update(streak=0,previous=False)
            s['last']=f['end_seconds']
            if s['base'] is None:
                s['prefix'].append(r)
                if len(s['prefix'])<20:expected[name]={'state':'fitting','ready':False};continue
                s['anchor']=float(np.mean([x[denom] for x in s['prefix']])) if denom else None
                s['base']={n:float(np.mean([x[n]*(s['anchor']/x[denom] if denom else 1.) for x in s['prefix']])) for n in names}
                expected[name]={'state':'baseline_ready','ready':False};continue
            representation=np.array([r[n] for n in names])*(s['anchor']/r[denom] if denom else 1.)
            base=np.array([s['base'][n] for n in names]);terms=(representation-base)/np.maximum(base,1.)
            raw=float(np.mean(np.abs(terms)));s['z']=raw if s['z'] is None else .3*raw+.7*s['z'];s['window'].append(raw)
            ucl=float(np.mean(s['window'])+3*(np.std(s['window'])+1e-6)*np.sqrt(.3/1.7))
            ready=len(s['window'])==20;above=bool(ready and s['z']>ucl);s['streak']=s['streak']+1 if above else 0
            alarm=s['streak']>=3
            expected[name]={'state':'observed','ready':ready,'raw':raw,'value':s['z'],'ucl':ucl,'above':above,
                            'alarm':alarm,'new_alarm':alarm and not s['previous'],'streak':s['streak'],'terms':dict(zip(names,terms.tolist()))}
            s['previous']=alarm
        assert equal(f['source_detectors'],expected),(f['stream_frame_id'],'candidate mismatch')
        common=f['signals'];ready=bool(common.get('ucl_ready')) and f['valid']
        if last_iie is not None and f['begin_seconds']-last_iie>.05:k_iie=0;prev_iie=False
        above=bool(ready and common['iie']>tau);k_iie=k_iie+1 if above else 0;alarm=bool(ready and k_iie>=3)
        expect={'ready':ready,'value':common.get('iie'),'threshold':tau,'above':above,'streak':k_iie,
                'alarm':alarm,'new_alarm':alarm and not prev_iie,'role':'fixed-resource observer;no S3 action/threshold update executed'}
        assert equal(f['iie_observer'],expect)
        prev_iie=alarm;last_iie=f['end_seconds'] if f['valid'] else None;observed+=1
    return {name:{'baseline':s['base'],'instruction_anchor':s['anchor'],'features':settings[name][0],
                  'denominator':settings[name][1]} for name,s in states.items()},observed
