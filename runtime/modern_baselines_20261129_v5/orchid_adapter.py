"""Offline Orchid decision adapter; pristine author bandit/Pareto code loaded safely.

Hardware/context acquisition is deliberately outside this module. The released
artifact leaves PMC acquisition and context construction as undefined functions.
"""
from contextlib import contextmanager
import hashlib
import random
import sys
import threading
import types
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parent
UPSTREAM=ROOT/'upstream/Orchid'
RNG_LOCK=threading.RLock()


def load_author_class():
    pareto=types.ModuleType('_orchid_author_pareto')
    exec(compile((UPSTREAM/'pareto.py').read_text(),str(UPSTREAM/'pareto.py'),'exec'),pareto.__dict__)
    source=(UPSTREAM/'gen_MorpLinUCB.py').read_text()
    assert source.count('theta_fair.T.dot(cntx)')==3 and source.count('theta_th.T.dot(cntx)')==3
    source=source.replace('from pareto import fast_non_dominated_sort','')
    # NumPy2 disallows assigning a length-one array to a scalar slot.
    source=source.replace('theta_fair.T.dot(cntx)','theta_fair.T.dot(cntx).item()')
    source=source.replace('theta_th.T.dot(cntx)','theta_th.T.dot(cntx).item()')
    namespace={'__name__':'orchid_author_numpy_compat','fast_non_dominated_sort':pareto.fast_non_dominated_sort}
    exec(compile(source,str(UPSTREAM/'gen_MorpLinUCB.py')+'[numpy_scalar_compat]','exec'),namespace)
    return namespace['Morp_LinUCB']


Morp_LinUCB=load_author_class()


def observation(ipc, isolated_ipc, contexts, fair_reward, th_reward, reward_definition,
                context_definition, sample_id):
    """Validate real telemetry plus externally specified author-compatible mapping.

    Neither isolated IPC nor the missing author 18-PC context is fabricated.
    fair_reward/th_reward must be derived by the caller's recorded specification.
    Normalized speedups are exposed for checking that specification.
    """
    ipc=np.asarray(ipc,dtype=float);alone=np.asarray(isolated_ipc,dtype=float)
    if ipc.shape not in ((1,),(2,)) or alone.shape!=ipc.shape or not np.all(np.isfinite([ipc,alone])):
        raise ValueError('Expected finite IPC/isolated IPC for actual active jobs (LC, optionally BE)')
    if np.any(ipc<0) or np.any(alone<=0):raise ValueError('Isolated IPC must be real and positive')
    context=np.asarray(contexts,dtype=float)
    if context.shape!=(3,1,18) or not np.all(np.isfinite(context)) or np.any(np.linalg.norm(context[:,0,:],axis=1)==0):
        raise ValueError('Supply three measured nonzero resource contexts of shape(3,1,18)')
    rewards=np.asarray([fair_reward,th_reward],dtype=float)
    if np.any(~np.isfinite(rewards)) or np.any(rewards<0):raise ValueError('Invalid measured rewards')
    if not reward_definition or not context_definition or sample_id is None:
        raise ValueError('Reward/context provenance and sample ID required')
    return dict(context=context,rewards=rewards,speedups=ipc/alone,
                reward_definition=reward_definition,context_definition=context_definition,sample_id=sample_id)


class Orchid:
    """Author dual-objective, per-resource Pareto CMAB with multiple versions.

    CPU/LLC slice: legal LC allocations1..6/1..12; BE gets remainder of10/20.
    MBA has one arm with100%/100%, not an invented partition of bandwidth.
    """
    def __init__(self,seed=42,multi_version_rounds=40,upper_lose_rounds=15,challengers=2):
        self.core_arms=[(c,10-c) for c in range(1,7)]
        self.llc_arms=[(w,20-w) for w in range(1,13)]
        self.mb_arms=[(100,100)]
        self.round=0;self.multi_version_rounds=multi_version_rounds
        self.upper_lose_rounds=upper_lose_rounds;self.challengers=challengers
        self.main=self._new(False);self.new=[];self.best=0;self.lose=0
        self.counts=np.zeros((challengers+1,3));self.pending=(2,7,0)
        self.trace=[];self.seen_samples=set()
        self.py_rng=random.Random(seed).getstate()
        self.np_rng=np.random.RandomState(seed).get_state()

    def _new(self,challenger):
        return Morp_LinUCB(18,.04 if challenger else .08,.009 if challenger else .018,2,
            len(self.core_arms),len(self.llc_arms),len(self.mb_arms),.98,.98,.3)

    @contextmanager
    def _rng(self):
        with RNG_LOCK:
            py,npstate=random.getstate(),np.random.get_state()
            random.setstate(self.py_rng);np.random.set_state(self.np_rng)
            try:yield
            finally:
                self.py_rng=random.getstate();self.np_rng=np.random.get_state()
                random.setstate(py);np.random.set_state(npstate)

    def action(self):
        c,l,b=self.pending
        return dict(cores=self.core_arms[c][0],ways=self.llc_arms[l][0],
                    be_cores=self.core_arms[c][1],be_ways=self.llc_arms[l][1],
                    mba_lc=100,mba_be=100,arm_indices=list(self.pending))

    def observe(self,measured_allocation,obs):
        if obs['sample_id'] in self.seen_samples:
            raise ValueError('A telemetry interval must not update the bandit twice')
        current=self.action()
        if tuple(measured_allocation)!=(current['cores'],current['ways'],100):
            raise ValueError('Feedback allocation must match the previous issued action')
        context=obs['context'];fair,th=map(float,obs['rewards'])
        if self.round>self.multi_version_rounds and not self.new:
            # Released train.py indexes empty lists; initialize real objects first.
            self.new=[self._new(True) for _ in range(self.challengers)]
        models=[self.main]+self.new
        proposals=[];scores=[];updated=self.best if self.new else 0
        with self._rng():
            for index,model in enumerate(models):
                if index==updated:model.update(*self.pending,fair,th,context)
                result=model.play(context)
                proposals.append(tuple(map(int,result[:3])))
                scores.append(np.asarray(result[3:],dtype=float))
        if not all(np.all(np.isfinite(v)) for v in scores):
            raise RuntimeError('Author score normalization nonfinite; no fabricated fallback action')
        selected=0
        if self.new:
            votes=np.zeros(len(models),dtype=int);nonoptimal=0
            for resource in range(3):
                optimal=0;value=scores[0][resource]
                for index in range(1,len(models)):
                    if value<=scores[index][resource]:value=scores[index][resource];optimal=index
                nonoptimal+=optimal!=0;votes[optimal]+=1;self.counts[optimal,resource]+=1
            if nonoptimal>=2:
                self.lose+=1;selected=int(votes.argmax())
            else:self.lose=0
            self.best=selected
        self.pending=proposals[selected]
        replaced=None
        if self.new and self.lose>=self.upper_lose_rounds:
            # Correct author version-index reduction axis, keeping earliest tie.
            champion=int(self.counts.sum(axis=1)[1:].argmax())
            self.main=self.new[champion];self.new[champion]=self._new(True)
            self.lose=0;self.counts[:]=0
            # The selected action stays pending. Remap its producing version.
            if selected==champion+1:self.best=0
            replaced=champion+1
        record=dict(round=self.round,sample_id=obs['sample_id'],measured=current,
                    updated_version=updated,selected_version=selected,replaced_version=replaced,
                    proposals=[list(p) for p in proposals],scores=[s.tolist() for s in scores],
                    speedups=obs['speedups'].tolist(),rewards=[fair,th],next_action=self.action(),
                    context_definition=obs['context_definition'],reward_definition=obs['reward_definition'])
        self.trace.append(record);self.seen_samples.add(obs['sample_id']);self.round+=1
        return record


def replay_trace_json(path,output=None):
    """Replay explicit measured-action observations; never assumes actions applied."""
    import json
    payload=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    policy=Orchid(**payload.get('settings',{}))
    for row in payload['observations']:
        obs=observation(**{k:row[k] for k in ('ipc','isolated_ipc','contexts','fair_reward',
            'th_reward','reward_definition','context_definition','sample_id')})
        policy.observe(row['measured_allocation'],obs)
    result=dict(status='offline_replay_complete',hardware_closed_loop_verified=False,
                observations=len(policy.trace),trace=policy.trace,next_action=policy.action())
    if output:Path(output).write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    import argparse,json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace');parser.add_argument('--output')
    args=parser.parse_args()
    result=replay_trace_json(args.trace,args.output)
    print(json.dumps({k:v for k,v in result.items() if k!='trace'},indent=2))
