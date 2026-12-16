"""Counter-only live control, frozen experimental relative RF, private actuator."""
import json,time,math
import numpy as np
from native_perf import Session
from signals_live import Signals
from detector_bank import Bank
from controller import Joint
from sampling import complete_pair,counter_rates
from rf_inference import FrozenRF
class Live:
    def __init__(self,out,tids,start,case,apply,defs,features,events,model,tau):
        self.out=out;self.tids=tids;self.start=start;self.case=case;self.apply=apply
        self.events=events;self.features=features;self.model=FrozenRF(model)
        self.common=Signals(defs['eie_features'],defs['iie_features'],20,20,.3,3)
        self.ctrl=Joint(dict(max_lc_cores=12),tau,Bank(defs),case['mode'],case['seed']) if case['mode']!='S' else None
        self.cores=8;self.ways=8;self.frames=[];self.sessions=[];self.actions=[];self.rf=[];self.reference=[];self.mu=None;self.pair=None;self.pending=None;self.roi=None
        self.new('main',1000,events)
    @property
    def process(self):return self.current.process
    def new(self,kind,interval,features):
        self.current=Session(self.out,kind,len(self.sessions),features,self.tids,self.start,interval);self.sessions.append(self.current)
    def append(self,f):
        f['stream_frame_id']=len(self.frames);f['observed_seconds']=time.monotonic()-self.start;self.frames.append(f)
    def end(self):
        for f in self.current.stop():self.append(f)
        self.pair=None
        if self.ctrl:self.ctrl.gap()
    def resolve(self,ticket,prediction):
        request=self.ctrl.resolve(ticket,prediction);action=None
        if request['changes_resources']:
            allocation=self.apply(request['to_cores'],request['to_ways'])
            action=dict(request,verified=True,verified_seconds=time.monotonic()-self.start,allocation=allocation)
            self.actions.append(action);self.cores=request['to_cores'];self.ways=request['to_ways'];self.common.intervened(action['verified_seconds'])
        self.ctrl.finish(request,action)
        learning=self.ctrl.s3.epoch is not None and len(self.ctrl.s3.epoch['fit'])<10
        self.new('main',500 if learning else 1000,self.events)
    def tick(self,roi):
        self.roi=roi
        for f in self.current.poll():
            self.append(f)
            if not f['full_interval']:continue
            assert f['valid'],'Incomplete/multiplex-invalid live PC interval'
            if roi is None or f['begin_seconds']<roi-self.start+1:continue
            if f['kind']=='rf':
                assert self.pending and self.mu is not None
                rates=np.asarray([f['events'][e]['count']/f['interval_seconds'] for e in self.features])
                v=np.divide(np.abs(rates-self.mu),self.mu,out=np.zeros_like(rates),where=self.mu>0)
                pred,prob,votes=self.model.infer([v]);prediction=int(pred[0])
                self.rf.append(dict(ticket=self.pending,frame_id=f['stream_frame_id'],input=v.tolist(),raw_rates=rates.tolist(),reference=self.mu.tolist(),prediction=prediction,probabilities=prob[0].tolist()))
                self.end();ticket=self.pending;self.pending=None;self.resolve(ticket,prediction);break
            combined=f;override=None
            if self.current.interval_ms==500:
                if self.ctrl:override=self.ctrl.s3.observe(f,self.common.half_second_iie(f),self.common.baseline)
                if self.pair is not None and complete_pair(self.pair,f):
                    rates=counter_rates([self.pair,f],self.events)
                    combined=dict(f,begin_seconds=self.pair['begin_seconds'],interval_seconds=self.pair['interval_seconds']+f['interval_seconds'],rates=rates or {},valid=rates is not None);self.pair=None
                else:self.pair=f;combined=None
            if combined is not None:
                signals=self.common.update(combined);f['signals']=signals
                if self.mu is None and combined['valid']:
                    self.reference.append([combined['rates'][e] for e in self.features])
                    if len(self.reference)==20:self.mu=np.mean(self.reference,axis=0)
                if self.ctrl:
                    channels,_,joint=self.ctrl.observe(combined,signals,self.common.baseline,self.cores,self.ways,policy_override=override)
                    f['channels']=channels;f['joint']=joint;ticket=joint['ticket']
                    if ticket:
                        self.end()
                        if ticket['needs_rf']:
                            assert self.mu is not None;self.pending=ticket;self.new('rf',1000,list(dict.fromkeys(self.features+['cpu-clock'])))
                        else:self.resolve(ticket,None)
                        break
            if self.current.interval_ms==500 and self.ctrl and self.ctrl.s3.epoch is not None and len(self.ctrl.s3.epoch['fit'])>=10:
                self.end();self.new('main',1000,self.events);break
    def stop(self):
        self.end()
        for name,value in [('actions.json',self.actions),('RF_results.json',self.rf),('RF_reference.json',dict(features=self.features,reference=self.mu.tolist() if self.mu is not None else None)),('policy.json',self.ctrl.snapshot() if self.ctrl else dict(mode='S')),('sessions.json',[dict(folder=s.out.name,kind=s.kind,interval_ms=s.interval_ms) for s in self.sessions])]:
            (self.out/name).write_text(json.dumps(value,indent=2)+'\n')
        return self.frames
