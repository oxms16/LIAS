"""Offline AMD16 release verifier; no workload or resource operations."""
import csv,hashlib,json,math,pickle,statistics,sys,tarfile
from collections import deque
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def verify(base,hashes):
    runtime=base/'runtime';runs=base/'runs'
    for name,digest in read(runtime/'manifest.json').items():assert hashlib.sha256((runtime/name).read_bytes()).hexdigest()==digest,name
    for name,digest in hashes.items():assert hashlib.sha256((runs/name).read_bytes()).hexdigest()==digest,name
    sys.path.insert(0,str(runtime));from rf_inference import FrozenRF
    model=FrozenRF(runtime/'model_arrays.npz');original=pickle.loads((runtime/'model.pkl').read_bytes())
    plan=read(runtime/'plan.json');defs=read(runtime/'sensor_definitions.json');rows=[];RF=0;formula=0
    assert read(runs/'exit.json')['passed'] and read(runs/'exit.json')['root_schemata_unchanged']
    for case in plan['cases']:
        p=runs/case['name'];s=read(p/'summary.json');raw=np.fromfile(p/'lats.bin',dtype='<u8').reshape(-1,3)
        assert len(raw)==s['measured_requests'] and abs(len(raw)-case['expected_records'])<=15
        assert np.all(raw[:,0]+raw[:,1]==raw[:,2]) and np.all(raw[:,2]>0)
        k=math.ceil(.99*len(raw))-1;assert np.partition(raw[:,2],k)[k]/1e6==s['P99_ms']
        assert float(np.mean(raw[:,2]>10000000))==s['violation_fraction']
        frames=read(p/'frames.json');sessions=read(p/'sessions.json');history=deque(maxlen=20)
        for index,session in enumerate(sessions):
            ff=[f for f in frames if f['segment']==index];groups={};events=set(ff[0]['events'])
            for fields in csv.reader((p/session['folder']/'events.csv').read_text().splitlines(),delimiter=';'):
                if len(fields)<6 or fields[3] not in events:continue
                bucket=groups.setdefault(float(fields[0]),{});assert fields[3] not in bucket
                try:
                    v=float(fields[1]);assert math.isfinite(v) and v>=0 and float(fields[5])>=10
                    v*=dict(msec=1e6,usec=1e3).get(fields[2],1)
                except (ValueError,AssertionError):v=None
                bucket[fields[3]]=dict(count=v,valid=v is not None)
            assert len(groups)==len(ff)
            for items,f in zip([v for _,v in sorted(groups.items())],ff):assert items==f['events']
        for i,f in enumerate(frames):
            sig=f.get('signals')
            if not sig or sig['state']=='invalid':continue
            rates=f['rates']
            if f['interval_seconds']<.8:
                prev=frames[i-1];assert prev['segment']==f['segment']
                dt=prev['interval_seconds']+f['interval_seconds'];rates={e:(prev['events'][e]['count']+f['events'][e]['count'])/dt for e in f['events']}
            if sig.get('reference'):
                assert len(history)==20
                for e,v in sig['reference'].items():assert math.isclose(v,math.fsum(h[e] for h in history)/20,rel_tol=1e-12,abs_tol=1e-9)
                terms=[abs((rates[e]-sig['reference'][e])/sig['reference'][e]) for e in defs['iie_features'] if sig['reference'][e]>0]
                assert math.isclose(math.fsum(terms)/len(terms),sig['iie'],rel_tol=1e-12,abs_tol=1e-12);formula+=1
            history.append(rates)
        a=read(p/'actions.json');cores,ways=8,8
        for action in a:
            assert action['from_cores']==cores and action['to_cores']-cores in (0,2) and action['to_cores']<=12
            assert action['from_ways']==ways and ways<=action['to_ways']<=12
            cores,ways=action['to_cores'],action['to_ways'];alloc=action['allocation']
            assert len(alloc['lc_cpus'])==cores and len(alloc['be_cpus'])==16-cores and not set(alloc['lc_cpus'])&set(alloc['be_cpus'])
        policy=read(p/'policy.json')
        for epoch in policy.get('active_iie',{}).get('epochs',[]):
            if len(epoch['fit'])==10:
                v=sorted(r['value'] for r in epoch['fit']);assert math.isclose(epoch['candidate_tau'],v[8]+.55*(v[9]-v[8]),rel_tol=1e-12,abs_tol=1e-12)
        rr=read(p/'RF_results.json')
        if rr:
            X=np.asarray([r['input'] for r in rr]);pred,prob,_=model.infer(X)
            for r in rr:
                rate=np.asarray(r['raw_rates']);mu=np.asarray(r['reference']);expected=np.divide(abs(rate-mu),mu,out=np.zeros_like(rate),where=mu>0)
                assert np.allclose(expected,r['input'],rtol=0,atol=1e-12)
            assert pred.tolist()==[r['prediction'] for r in rr] and np.array_equal(pred,original.predict(X))
            assert np.allclose(prob,original.predict_proba(X),rtol=0,atol=1e-12);RF+=len(rr)
        be=s['BE']
        for job in be['completed_jobs']:
            log=(runs/job['log']).read_text();line=next(x for x in log.splitlines() if x.startswith('LIAS_FM_METRICS '));assert json.loads(line.split(' ',1)[1])==job['metrics']
            assert 'transaction number is 250000' in log and job['metrics']['exit_code']==0
        row=dict(name=case['name'],formal=case['formal'],mode=case['mode'],seed=case['seed'],requests=len(raw),P99_ms=s['P99_ms'],violation_percent=s['violation_fraction']*100,
            BE_per_completed_job_median=statistics.median(be['full_job_throughputs']) if be['full_job_throughputs'] else None,BE_jobs=len(be['completed_jobs']),BE_right_censored=be['right_censored_jobs'],final_cores=cores,final_ways_per_domain=ways)
        rows.append(row);print('Verified '+case['name'],flush=True)
    formal=[r for r in rows if r['formal']];assert len(formal)==12
    groups={m:dict(runs=3,P99_ms=statistics.median(r['P99_ms'] for r in formal if r['mode']==m),violation_percent=statistics.median(r['violation_percent'] for r in formal if r['mode']==m),BE_per_completed_job_median=statistics.median(r['BE_per_completed_job_median'] for r in formal if r['mode']==m)) for m in 'SBIC'}
    return dict(passed=True,runs=len(rows),formal_runs=12,formal_requests=sum(r['requests'] for r in formal),RF_checks=RF,IIE_formula_checks=formula,groups=groups,cases=rows,
        BE_QoS_gated=False,BE_unit='transactions/s per completed job; median within run then across runs',hardware_executed=False)
def main():
    data=ROOT/'data/amd_portability_20261216';base=ROOT/'reproduced/amd_portability_20261216';base.mkdir(parents=True,exist_ok=True)
    import shutil
    shutil.copytree(ROOT/'runtime/amd16_effect_20261215',base/'runtime',dirs_exist_ok=True)
    for a in read(data/'archives.json'):
        p=ROOT/a['path'];assert hashlib.sha256(p.read_bytes()).hexdigest()==a['sha256']
        with tarfile.open(p) as t:
            for m in t.getmembers():assert m.isfile() or m.isdir();assert (base/m.name).resolve().is_relative_to(base.resolve())
            t.extractall(base,filter='data')
    result=verify(base,read(data/'raw_hashes.json'));assert result==read(data/'verification.json')
    (base/'verification.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='cases'},indent=2))
if __name__=='__main__':main()
