"""Deterministic synthetic decision checks; no hardware or performance evidence."""
import hashlib
import json
import random
from pathlib import Path
import numpy as np
from orchid_adapter import Orchid,observation,replay_trace_json,UPSTREAM,ROOT


def run(seed=42,inputs=None):
    policy=Orchid(seed=seed,multi_version_rounds=3,upper_lose_rounds=1)
    assert policy.action()['cores']==3 and policy.action()['ways']==8
    rng=np.random.RandomState(123)
    for i in range(18):
        action=policy.action()
        contexts=rng.uniform(.1,1.,(3,1,18))
        obs=observation([1.2+i*.01,.7],[2.,1.4],contexts,
                        .5,.8,'synthetic explicit rewards;not measured',
                        'synthetic 18-feature vectors;not selected PMCs',f'synthetic_{i}')
        prior=np.copy(policy.main.A_c_fair[action['arm_indices'][0]])
        if i==0:
            try:policy.observe((4,8,100),obs)
            except ValueError:pass
            else:raise AssertionError('Mismatched action feedback accepted')
        record=policy.observe((action['cores'],action['ways'],100),obs)
        if inputs is not None:
            inputs.append(dict(measured_allocation=[action['cores'],action['ways'],100],
                ipc=[1.2+i*.01,.7],isolated_ipc=[2.,1.4],contexts=contexts.tolist(),
                fair_reward=.5,th_reward=.8,reward_definition=obs['reward_definition'],
                context_definition=obs['context_definition'],sample_id=obs['sample_id']))
        assert record['measured']==action
        if i==0:
            expected=prior+np.outer(obs['context'][0,0],obs['context'][0,0])
            np.testing.assert_allclose(policy.main.A_c_fair[action['arm_indices'][0]],expected)
        assert 1<=record['next_action']['cores']<=6 and 1<=record['next_action']['ways']<=12
        assert action['cores']+action['be_cores']==10 and action['ways']+action['be_ways']==20
        assert record['next_action']['mba_lc']==100
    assert any(len(r['proposals'])==3 for r in policy.trace)
    assert any(r['replaced_version'] is not None for r in policy.trace)
    return policy.trace


if __name__=='__main__':
    random.seed(1234);np.random.seed(1234)
    before_py=random.getstate();before_np=np.random.get_state()
    inputs=[];trace=run(inputs=inputs);again=run()
    assert trace==again
    assert random.getstate()==before_py
    after_np=np.random.get_state()
    assert all(np.array_equal(a,b) for a,b in zip(before_np,after_np))
    input_path=ROOT/'orchid_synthetic_trace_input.json'
    input_path.write_text(json.dumps(dict(synthetic_only=True,
        settings=dict(seed=42,multi_version_rounds=3,upper_lose_rounds=1),observations=inputs),indent=2)+'\n')
    assert replay_trace_json(input_path)['trace']==trace
    identity={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in UPSTREAM.iterdir() if p.is_file()}
    output=dict(status='offline_decision_engine_passed',hardware_closed_loop_verified=False,
        source_commit='1fb018442e4a962bd9cd99ea779aa53f0b79c5ec',source_sha256=identity,
        adapter_sha256=hashlib.sha256((ROOT/'orchid_adapter.py').read_bytes()).hexdigest(),
        checks=['actual_author_class','actual_author_pareto','real_update_matrix',
                'feedback_action_pairing','deterministic_rng_isolation','legal_complementary_arms',
                'multiversion_initialization','multiversion_replacement','explicit_JSON_replay'],
        trace=trace)
    (ROOT/'orchid_offline_identity.json').write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps({k:v for k,v in output.items() if k not in ['source_sha256','trace']},indent=2))
