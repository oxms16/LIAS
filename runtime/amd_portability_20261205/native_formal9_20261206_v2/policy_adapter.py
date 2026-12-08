"""Static baseline collects the same observations and never creates a ticket."""
from controller import Joint


class StaticJoint(Joint):
    def observe(self,frame,common,baseline,cores,ways,policy_override=None):
        assert self.pending is None and (cores,ways)==(2,8)
        assert policy_override is None,'Static has no action-learning phase'
        channels,observer=self.bank.observe(frame,common)
        policy=self.s3.observe(frame,common,baseline)
        return channels,observer,dict(policy=policy,reason='fixed_static_allocation',
                                     rf_requested=False,iie_requested=False,ticket=None)
    def resolve(self,*args,**kwargs):raise AssertionError('Static must not resolve a resource request')
    def finish(self,*args,**kwargs):raise AssertionError('Static must not apply/learn a resource action')


def make_controller(plan,tau,bank,mode,seed):
    if mode=='S':return StaticJoint(plan,tau,bank,'S',seed)
    assert mode in ('I','C')
    return Joint(plan,tau,bank,mode,seed)
