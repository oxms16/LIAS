"""Use the already-selected offline formula verbatim; no driver/QoS inputs."""
import sys
from design import ROOT, HERE
sys.path.insert(0,str(ROOT/'eie_screen_20261106'))
from screen import Candidate
sys.path.insert(0,str(HERE))

class Bank:
    def __init__(self,p,tau):
        self.p,self.tau=p,tau
        old,new=p['eie_features'],p['source_spec']['candidate_features']
        self.members={'original10':Candidate(old),'original10_per_instruction':Candidate(old,'instructions'),
                      'stall2_native':Candidate(new),'stall2_per_instruction':Candidate(new,'instructions')}
        self.streak=0; self.last=None; self.previous=False

    def observe(self,frame,common):
        f={'rates':frame['rates'],'valid':frame['valid'],'begin':frame['begin_seconds'],'end':frame['end_seconds']}
        result={k:d.update(f) for k,d in self.members.items()}
        ready=bool(common.get('ucl_ready')) and frame['valid']
        gap=self.last is not None and f['begin']-self.last>.05
        if gap: self.streak=0; self.previous=False
        above=bool(ready and common['iie']>self.tau)
        self.streak=self.streak+1 if above else 0
        alarm=ready and self.streak>=3
        iie={'ready':ready,'value':common.get('iie'),'threshold':self.tau,'above':above,
             'streak':self.streak,'alarm':bool(alarm),'new_alarm':bool(alarm and not self.previous),
             'role':'fixed-tau diagnostic only;use joint.policy and allocation for active state'}
        self.previous=bool(alarm); self.last=f['end'] if frame['valid'] else None
        return result,iie

    def snapshot(self):
        return {name:{'baseline':d.base,'instruction_anchor':float(d.anchor) if d.anchor is not None else None,
                      'features':d.features,'denominator':d.denominator} for name,d in self.members.items()}
