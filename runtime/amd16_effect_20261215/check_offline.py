"""Exercise live counter-to-action and accelerated learning without hardware."""
import json,pickle
from pathlib import Path
import numpy as np
import live
from controller import Joint,route
BASE=Path(__file__).resolve().parent
plan=json.loads((BASE/'plan.json').read_text());events=json.loads((BASE/'event_pool.json').read_text())['events']
defs=json.loads((BASE/'sensor_definitions.json').read_text())
class Process:returncode=0
class Fake:
    def __init__(self,out,kind,index,events,tids,start,interval):
        self.out=out/(kind+'_'+str(index));self.kind=kind;self.index=index;self.events=events;self.interval_ms=interval;self.process=Process();self.queue=[]
    def poll(self):q=self.queue;self.queue=[];return q
    def stop(self):return self.poll()
live.Session=Fake
real_clock=live.time.monotonic
fake_now=0.
live.time.monotonic=lambda:fake_now
for mode in ('S','I','C','B'):
    actions=[];previous_cpu=[8]
    def apply(n,w):
        actions.append((n,w));assert n in (8,10,12) and n-previous_cpu[0] in (0,2)
        previous_cpu[0]=n
        return dict(lc_cpus=list(range(n)))
    l=live.Live(BASE,[1],0,dict(mode=mode,seed=1),apply,defs,plan['features'],events,BASE/'model_arrays.npz',plan['initial_tau'])
    t=2.
    for i in range(110):
        dt=l.current.interval_ms/1000;factor=1 if t<48 else 3
        fake_now=t+dt+.01
        rates={e:factor*1000. for e in l.current.events}
        f=dict(kind=l.current.kind,segment=l.current.index,begin_seconds=t,end_seconds=t+dt,interval_seconds=dt,
            full_interval=True,valid=True,rates=rates,events={e:dict(count=v*dt,valid=True) for e,v in rates.items()})
        l.current.queue=[f];l.tick(0);t+=dt
    if mode=='S':assert not actions
    if mode=='I':
        assert actions and all(n in (10,12) for n,w in actions)
        assert any(len(e['fit'])==10 for e in l.ctrl.s3.epochs)
        assert any(s.interval_ms==500 for s in l.sessions) and l.current.interval_ms==1000
    if l.ctrl:
        for rf in (0,1,2,3):
            ticket=dict(needs_rf=True,iie_branch=False,from_cores=8,from_ways=8,growth=2)
            r=l.ctrl.resolve_resources(ticket,rf)
            assert r['to_cores']==(10 if rf==1 else 8)
live.time.monotonic=real_clock
from rf_inference import FrozenRF
rows=json.loads((BASE.parent/'amd16_rf_paired_20261215/analysis/phase_vectors.json').read_text());X=np.asarray([r['relative'] for r in rows])
model=pickle.loads((BASE/'model.pkl').read_bytes());p,prob,_=FrozenRF(BASE/'model_arrays.npz').infer(X)
assert np.array_equal(p,model.predict(X)) and np.allclose(prob,model.predict_proba(X),atol=1e-12,rtol=0)
receipt=dict(passed=True,counter_triggered_two_core_actions=True,half_second_learning_and_resume=True,static_no_actions=True,RF_export_identical_rows=len(X),hardware_started=False)
(BASE/'offline_checks.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
