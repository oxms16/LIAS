"""The qualified original EIE and native auxiliary A; no Intel path imports."""
from auxiliary_source import Candidate

class Bank:
    def __init__(self,parameters):
        self.members={'stall2_per_instruction':Candidate(parameters['A_features'],'instructions')}
        self.last=None;self.streak=0;self.previous=False
    def observe(self,frame,common):
        original=dict(state=common['state'],ready=common['ucl_ready'],
            raw=common.get('raw_eie'),value=common.get('eie'),ucl=common.get('ucl'),
            above=common.get('eie_above',False),alarm=common.get('eie_alarm',False),
            new_alarm=common.get('eie_new_alarm',False),streak=common.get('eie_streak',0),
            terms=common.get('eie_terms',{}))
        auxiliary=self.members['stall2_per_instruction'].update(dict(rates=frame['rates'],valid=frame['valid'],
            begin=frame['begin_seconds'],end=frame['end_seconds']))
        return dict(original10=original,stall2_per_instruction=auxiliary),{}
    def snapshot(self):
        return {name:dict(baseline=d.base,instruction_anchor=float(d.anchor) if d.anchor is not None else None,
                          features=d.features,denominator=d.denominator) for name,d in self.members.items()}
