"""Accepted joint table and generalized S3 state; portable, counter-only."""
import copy
import math
import random
from collections import Counter,deque


def q95(values, quantile=.95):
    v=sorted(values);at=(len(v)-1)*quantile;lo=math.floor(at);hi=math.ceil(at)
    return v[lo]+(v[hi]-v[lo])*(at-lo)


def p_limit(parameters, name, default):
    return parameters.get(name, default)


class S3:
    def __init__(self,tau, *, samples=10, beta=.5, quantile=.95, confirmation=3, gap_tolerance=.05):
        self.samples,self.beta,self.quantile,self.confirmation,self.gap_tolerance=samples,beta,quantile,confirmation,gap_tolerance
        self.tau0=self.tau=tau;self.base=None;self.epochs=[];self.epoch=None;self.count=0;self.last=None
    def gap(self):self.count=0;self.last=None
    def observe(self,f,common,baseline):
        old=self.tau;phase='initial';ready=False;member=False;candidate=None;update=None
        if baseline is not None:
            self.base=dict(baseline)
        good=f['valid'] and common.get('state')=='observed' and common.get('iie') is not None
        value=common.get('iie') if good else None
        if not good:self.gap();phase='invalid' if common.get('state')=='invalid' else 'initial'
        else:
            if self.last is not None and f['begin_seconds']-self.last>self.gap_tolerance:self.count=0
            self.last=f['end_seconds'];e=self.epoch
            if e is None:phase='pre_action';ready=bool(common['ucl_ready'])
            elif f['begin_seconds']<e['verified_seconds']:phase='boundary'
            elif len(e['fit'])<self.samples:
                phase='learning';member=True;e['fit'].append(dict(frame_id=f['stream_frame_id'],begin=f['begin_seconds'],end=f['end_seconds'],value=value))
                if len(e['fit'])==self.samples:
                    e['candidate_tau']=q95([x['value'] for x in e['fit']], self.quantile);e['fit_end']=f['end_seconds']
                    e['fit_observed']=f['observed_seconds'];self.tau=(1-self.beta)*old+self.beta*e['candidate_tau'];update='fit_initial_smooth'
                    e['tau_updates'].append(dict(frame_id=f['stream_frame_id'],before=old,candidate=e['candidate_tau'],after=self.tau,kind=update))
            else:
                assert f['begin_seconds']>=e['fit_end']-1e-9 and f['observed_seconds']>=e['fit_observed']
                phase='active';ready=True
        above=bool(ready and value>old);self.count=min(self.confirmation,self.count+1) if above else 0
        alarm=bool(ready and self.count>=self.confirmation)
        # An unfinished positive confirmation is unknown, not evidence of low pressure.
        state=True if alarm else False if ready and not above else None
        return dict(value=value,threshold=old,ready=ready,phase=phase,fit_member=member,above=above,
                    streak=self.count,alarm=alarm,state=state,tau_after=self.tau,tau_update_kind=update)
    def smooth(self,f):
        e=self.epoch
        if e is None:return None
        old=self.tau;self.tau=(1-self.beta)*old+self.beta*e['candidate_tau']
        update=dict(frame_id=f['stream_frame_id'],before=old,candidate=e['candidate_tau'],after=self.tau,kind='future_smooth')
        e['tau_updates'].append(update);return update
    def intervene(self,action):
        assert action['verified'] and action['changes_resources']
        e=dict(action_id=action['id'],verified_seconds=action['verified_seconds'],from_cores=action['from_cores'],to_cores=action['to_cores'],
               from_ways=action['from_ways'],to_ways=action['to_ways'],tau_before=self.tau,fit=[],candidate_tau=None,
               fit_end=None,fit_observed=None,tau_updates=[],cause=action['action_role'])
        self.epochs.append(e);self.epoch=e;self.gap()
    def snapshot(self):return copy.deepcopy(dict(tau0=self.tau0,tau=self.tau,baseline=self.base,epochs=self.epochs))


def route(e,a,i,mode):
    if mode=='B':return bool(e or a),False,'aux_confirmed' if a else 'original_EIE_only' if e else 'none'
    if mode=='I':return False,i is True,'internal_only' if i is True else 'none'
    assert mode=='C'
    if a:return True,i is True,'aux_confirmed'
    if e and i is False:return True,False,'original_without_confirmed_internal'
    if e and i is True:return False,True,'original_deferred_internal_priority'
    if i is True:return False,True,'internal_only'
    return False,False,'original_pending_internal' if e else 'none'


class Joint:
    def __init__(self,p,tau,bank,mode='C',seed=1, *, learning=None, detection=None):
        self.p,self.bank,self.mode=p,bank,mode;self.s3=S3(tau, **(learning or {}))
        self.previous={};self.history=deque(maxlen=5);self.random=random.Random(seed+42)
        self.sequence=0;self.pending=None;self.block_until=-1.;self.reset_serial=0
    def gap(self):
        self.reset_serial+=1
        self.s3.gap()
        for d in self.bank.members.values():d.streak=0;d.previous=False;d.last_end=None
        self.bank.streak=0;self.bank.previous=False;self.bank.last=None
    def observe(self,f,common,baseline,cores,ways,policy_override=None):
        assert self.pending is None
        channels,observer=self.bank.observe(f,common)
        policy=policy_override if policy_override is not None else self.s3.observe(f,common,baseline)
        e=channels['original10'];a=channels['stall2_per_instruction']
        rf,ii,reason=route(bool(e.get('alarm')),bool(a.get('alarm')),policy['state'],self.mode)
        e_ready=e.get('ready',False);a_ready=a.get('ready',False)
        rf=rf and (e_ready or a_ready) and f['begin_seconds']>=self.block_until
        ii=ii and f['begin_seconds']>=self.block_until
        needs_rf=rf and (cores<p_limit(self.p, "max_cores", 6) or ways<p_limit(self.p, "max_ways", 12));cpu_request=ii and cores<p_limit(self.p, "max_cores", 6)
        trigger='original10' if e.get('alarm') else 'stall2_per_instruction'
        score=e.get('value');previous=self.previous.get('original10')
        growth=(score-previous)/previous if score is not None and previous is not None and previous>0 else 0.
        for name in ['original10','stall2_per_instruction']:
            if channels[name].get('state')=='observed':self.previous[name]=channels[name]['value']
        ticket=None
        if needs_rf or cpu_request:
            self.sequence+=1
            ticket=dict(id=self.sequence,trigger_frame_id=f['stream_frame_id'],trigger_end_seconds=f['end_seconds'],trigger_observed_seconds=f['observed_seconds'],
                        eie_branch=bool(rf),iie_branch=bool(ii),needs_rf=bool(needs_rf),reason=reason,from_cores=cores,from_ways=ways,
                        threshold=policy['threshold'],iie=policy['value'],growth=growth,trigger_channel=trigger,
                        triggering_value=channels[trigger].get('value'),growth_source='original10',growth_value=score,action_role='counter_triggered')
            self.pending=dict(ticket)
        elif policy['ready'] and policy['phase']=='active':
            update=self.s3.smooth(f);policy['tau_update_kind']='future_smooth';policy['tau_after']=self.s3.tau
        return channels,observer,dict(policy=policy,reason=reason,rf_requested=bool(rf),iie_requested=bool(ii),ticket=ticket)
    def resolve(self,ticket,rf=None):
        assert self.pending==ticket
        return self.resolve_resources(ticket,rf)
    def resolve_resources(self,ticket,rf):
        out=dict(ticket);cpu=p_limit(self.p, 'iie_cpu_step', 1) if ticket['iie_branch'] else 0;cache=0
        if ticket['needs_rf']:
            assert rf in [0,1,2,3]
            out.update(raw_rf=rf,resolved_rf=rf,rf0_fallback_used=False)
            if rf==1:cpu=max(cpu,p_limit(self.p, 'cpu_small_step', 1) if ticket['growth']<p_limit(self.p, 'growth_boundary', 1.) else p_limit(self.p, 'cpu_large_step', 2))
            elif rf in [2,3]:cache=p_limit(self.p, 'cache_small_step', 2) if ticket['growth']<p_limit(self.p, 'growth_boundary', 1.) else p_limit(self.p, 'cache_large_step', 4)
        else:assert rf is None
        out.update(to_cores=min(p_limit(self.p, 'max_cores', 6),ticket['from_cores']+cpu),to_ways=min(p_limit(self.p, 'max_ways', 12),ticket['from_ways']+cache),
                   requested_cpu_step=cpu,requested_way_step=cache)
        out['changes_resources']=out['to_cores']!=out['from_cores'] or out['to_ways']!=out['from_ways']
        return out
    def finish(self,plan,action=None):
        if self.pending is not None:assert self.pending['id']==plan['id'];self.pending=None
        if action is not None and self.mode in ['I','C']:
            self.s3.intervene(action);self.block_until=action['verified_seconds']
        self.gap()
    def snapshot(self):return dict(eie_bank=self.bank.snapshot(),active_iie=self.s3.snapshot(),pending=self.pending,rf_history=list(self.history),sequence=self.sequence,mode=self.mode)
