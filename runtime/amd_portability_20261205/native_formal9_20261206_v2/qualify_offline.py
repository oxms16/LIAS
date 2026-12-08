"""Meaningful routing/cap/learning checks, without launching or claiming hardware."""
import importlib.util
import math
from pathlib import Path
from types import SimpleNamespace
from common_io import BASE,read,sha,save
from controller import Joint,S3,route
from detector_bank import Bank


def main():
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    old=BASE.parent/'native_online_technical_20261206'
    spec=importlib.util.spec_from_file_location('qualified_old_controller',old/'controller.py')
    original=importlib.util.module_from_spec(spec);spec.loader.exec_module(original)
    # The adaptation must contain exactly the configured platform-cap changes.
    expected=(old/'controller.py').read_text().replace('cores<6',"cores<self.p['max_lc_cores']").replace('min(6,',"min(self.p['max_lc_cores'],")
    assert (BASE/'controller.py').read_text()==expected
    assert route is not original.route
    routes=0
    for mode in ('B','I','C'):
        for e in (False,True):
            for a in (False,True):
                for internal in (None,False,True):
                    assert route(e,a,internal,mode)==original.route(e,a,internal,mode);routes+=1
    native=Joint({'max_lc_cores':3},.1,Bank(read(BASE/'adapter.json')))
    reference=original.Joint({},.1,Bank(read(BASE/'adapter.json')))
    resolves=0
    for cores in (2,3):
        for ways in (8,10,12):
            for internal in (False,True):
                for rf in (0,1,2,3):
                    for growth in (0.,1.5):
                        ticket=dict(from_cores=cores,from_ways=ways,iie_branch=internal,needs_rf=True,growth=growth)
                        actual=native.resolve_resources(ticket,rf);wanted=reference.resolve_resources(ticket,rf)
                        wanted['to_cores']=min(3,wanted['to_cores'])
                        wanted['changes_resources']=wanted['to_cores']!=cores or wanted['to_ways']!=ways
                        assert actual==wanted
                        assert actual['to_cores']<=3 and actual['to_ways']<=12
                        assert actual['requested_cpu_step']==max(1 if internal else 0,(1 if growth<1 else 2) if rf==1 else 0)
                        if rf==0 and not internal:assert not actual['changes_resources'] and not actual['rf0_fallback_used']
                        resolves+=1
    class PrescribedBank:
        def __init__(self):self.members={};self.streak=0;self.previous=False;self.last=None
        def observe(self,f,common):
            return dict(original10=dict(alarm=True,ready=True,value=1.,state='observed'),
                        stall2_per_instruction=dict(alarm=True,ready=True,value=1.,state='observed')),{}
    capped=Joint({'max_lc_cores':3},.1,PrescribedBank())
    f=dict(stream_frame_id=0,valid=True,begin_seconds=1.,end_seconds=2.,observed_seconds=2.)
    _,_,decision=capped.observe(f,{},None,3,12,policy_override=dict(state=True,threshold=.1,value=.2,ready=True,phase='active'))
    assert decision['ticket'] is None,'No RF/CPU ticket when both resource caps reached'
    # Reuse actual ten half-second values from the completed privileged probe.
    policy=read(old/'runs/action_s6491/policy.json');epoch=policy['epochs'][0]
    state=S3(policy['tau0']);state.intervene(dict(id=1,verified=True,changes_resources=True,
        verified_seconds=epoch['verified_seconds'],from_cores=2,to_cores=3,from_ways=8,to_ways=12,action_role='offline_fixture'))
    for fit in epoch['fit']:
        frame=dict(stream_frame_id=fit['frame_id'],valid=True,begin_seconds=fit['begin'],end_seconds=fit['end'],observed_seconds=fit['end'])
        outcome=state.observe(frame,dict(state='observed',iie=fit['value'],ucl_ready=True),None)
        assert outcome['phase']=='learning' and not outcome['ready']
    assert math.isclose(state.tau,policy['tau'],rel_tol=1e-12)
    assert len(state.epoch['fit'])==10
    # The first fresh1s observations after a gap must reconfirm three times.
    state.gap();end=epoch['fit_end']
    for index in range(3):
        frame=dict(stream_frame_id=1000+index,valid=True,begin_seconds=end+index,end_seconds=end+index+1,observed_seconds=end+index+1)
        outcome=state.observe(frame,dict(state='observed',iie=state.tau+1.,ucl_ready=True),None)
        assert outcome['state']==(True if index==2 else None)
    before=state.tau;state.smooth(frame)
    assert math.isclose(state.tau,.5*before+.5*state.epoch['candidate_tau'],rel_tol=1e-12)
    record=dict(passed=True,source_manifest_sha256=sha(BASE/'source_manifest.json'),
                routing_cases=routes,resource_resolution_cases=resolves,capped_ticket_suppressed=True,
                real_half_values_replayed=10,reconfirmation_checks=3,future_smooth_checked=True,
                hardware_started=False,counter_triggered_closedloop_qualified=False)
    save(BASE/'offline_qualification.json',record)
    print(__import__('json').dumps(record,indent=2))


if __name__=='__main__':main()
