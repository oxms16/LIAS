"""Offline algebraic check, without importing LIAS or its detection state machine."""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import statistics


def check(root):
    configs=json.loads((root/'effective_configs.json').read_text())
    frames=[json.loads(l) for l in (root/'frames.jsonl').read_text().splitlines()]
    signals=[json.loads(l) for l in (root/'signals.jsonl').read_text().splitlines()]
    states={name:dict(reference=deque(maxlen=c['detection']['reference_samples']),
        ucl=deque(maxlen=c['detection']['ucl_window']),z=None,last=None,e_count=0,i_count=0)
        for name,c in configs.items()}
    counts=dict.fromkeys(configs,0)
    def equal(value,expected):
        if value is None or expected is None:
            assert value is expected,(value,expected)
        else:assert math.isclose(value,expected,rel_tol=1e-10,abs_tol=1e-12),(value,expected)
    assert len(frames)==len(signals)
    for f,output in zip(frames,signals):
        name=f['application'];c=configs[name];s=states[name];d=c['detection'];x=f['rates']
        observed=output['signals'];policy=output['iie_policy']
        assert output['ticket'] is None
        features=set(c['eie_features'])|set(c['iie_features'])
        good=f['valid'] and f['full_interval'] and .8<=f['interval_seconds']<=1.5
        good=good and x is not None and all(p in x and math.isfinite(x[p]) and x[p]>=0 for p in features)
        if not good:
            s.update(last=None,e_count=0,i_count=0)
            assert observed['state']=='invalid'
            continue
        adjacent=s['last'] is not None and abs(f['begin_seconds']-s['last'])<=d['gap_tolerance_seconds']
        s['last']=f['end_seconds']
        if len(s['reference'])<s['reference'].maxlen:
            s['reference'].append(x)
            assert observed['state']=='fitting'
            continue
        means={p:math.fsum(r[p] for r in s['reference'])/len(s['reference']) for p in features}
        for p,value in means.items():equal(value,observed['reference'][p])
        def magnitude(names):
            values=[abs((x[p]-means[p])/means[p]) for p in names if means[p]>0]
            return math.fsum(values)/len(values) if values else None
        raw,iie=magnitude(c['eie_features']),magnitude(c['iie_features'])
        if not adjacent or raw is None:s['e_count']=0
        ucl=None
        if raw is not None:
            s['z']=raw if s['z'] is None else d['alpha']*raw+(1-d['alpha'])*s['z']
            s['ucl'].append(s['z'])
            if len(s['ucl'])==s['ucl'].maxlen:
                ucl=math.fsum(s['ucl'])/len(s['ucl'])+d['limit']*math.sqrt(d['alpha']/(2-d['alpha']))*statistics.stdev(s['ucl'])
            s['e_count']=s['e_count']+1 if ucl is not None and s['z']>ucl else 0
        equal(raw,observed['raw_eie']);equal(s['z'] if raw is not None else None,observed['eie'])
        equal(ucl,observed['ucl']);equal(iie,observed['iie'])
        assert observed['eie_alarm']==(s['e_count']>=d['eie_confirmation'])
        assert observed['eie_new_alarm']==(s['e_count']==d['eie_confirmation'])
        if not adjacent:s['i_count']=0
        tau=c['learning']['initial_tau']
        s['i_count']=min(d['iie_confirmation'],s['i_count']+1) if iie is not None and ucl is not None and iie>tau else 0
        equal(tau,policy['threshold']);equal(tau,policy['tau_after'])
        assert policy['streak']==s['i_count']
        assert policy['alarm']==(s['i_count']>=d['iie_confirmation'])
        s['reference'].append(x);counts[name]+=1
    result=dict(passed=True,formula_observations=counts,frames=len(frames),
        independent_of_lias_imports=True,checks=['prior moving reference','absolute relative deviations',
        'EWMA','smoothed-window sample-SD UCL','EIE confirmations','IIE confirmations','unchanged tau'])
    (root/'independent_formula_audit.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run',type=Path);args=parser.parse_args()
    print(json.dumps(check(args.run),indent=2))
