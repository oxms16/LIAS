"""Select a qualifying calibration load independently of evaluation results."""
import hashlib
import math
from protocol import FORMULA, read, sha, write

def quantile(values, q):
    if not values or not 0 < q < 1 or not all(math.isfinite(x) for x in values):
        raise ValueError('Finite nonempty quantile input required')
    v=sorted(values); at=(len(v)-1)*q; lo=math.floor(at); hi=math.ceil(at)
    return v[lo]+(v[hi]-v[lo])*(at-lo)

def signature(v):
    # Candidate threshold percentile and beta do not alter raw calibration acquisition.
    import json
    payload=dict(features=v['iie_features'], normal_ms=v['normal_ms'], reference_frames=20)
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()

def select(records, expected_qps, expected_seeds, q):
    groups={level:[] for level in expected_qps}
    seen=set()
    for record in records:
        key=(record['qps'],record['seed'])
        if key in seen or key[0] not in groups or key[1] not in expected_seeds:
            raise ValueError('Unexpected or duplicate calibration repetition')
        seen.add(key);groups[key[0]].append(record)
    if seen != {(qps,seed) for qps in expected_qps for seed in expected_seeds}:
        raise ValueError('Incomplete calibration grid; failed runs must remain recorded')
    safe=[]
    for qps, runs in groups.items():
        if all(r['status']=='passed' and len(r['values'])>=FORMULA['minimum_calibration_samples']
               and len(r['reports'])>=20 and all(math.isfinite(x) and x>=0 for x in r['reports'])
               and sum(x>FORMULA['calibration_qos_ms'] for x in r['reports'])/len(r['reports'])
                   <= FORMULA['calibration_max_violation_fraction'] for r in runs):
            safe.append(qps)
    if not safe:
        raise ValueError('No qualifying level; do not substitute an old threshold')
    chosen=max(safe)
    values=[x for r in groups[chosen] for x in r['values']]
    return dict(selected_qps=chosen,tau=quantile(values,q),quantile=q,samples=len(values),
                safe_levels=safe,definition=FORMULA)

def from_run(root, variant, plan):
    protocol=read(root/'protocol.json')
    if protocol['stage']!='calibration' or protocol['formula']!=plan['formula']:
        raise ValueError('Expected independent calibration batch')
    target=signature(variant);records=[];sources={str(root/'protocol.json'):sha(root/'protocol.json')}
    for case in protocol['cases']:
        if signature(case['variant'])!=target:
            continue
        folder=root/case['id'];result=read(folder/'summary.json')
        effective=read(folder/'effective_protocol.json')
        if signature(effective['hyperparameters'])!=target:
            raise ValueError('Calibration effective acquisition settings differ from planned signature')
        report=read(folder/'reports.json')
        begin=result['qps_write_seconds']+FORMULA['calibration_guard_s']
        end=result['LC_exit_seconds']
        with (folder/'frames.jsonl').open(encoding='utf-8') as f:
            import json
            frames=[json.loads(line) for line in f]
        values=[x['signals']['iie'] for x in frames if x['kind']=='main' and x['valid']
                and x['begin_seconds']>=begin and x['end_seconds']<=end
                and x.get('signals',{}).get('iie') is not None]
        reports=[x['p99_ms'] for x in report if begin<=x['observed_seconds']<=end]
        records.append(dict(qps=case['calibration_qps'],seed=case['seed'],status=result['status'],values=values,reports=reports))
        for name in ['summary.json','reports.json','frames.jsonl','effective_protocol.json']:
            sources[str(folder/name)]=sha(folder/name)
    outcome=select(records,plan['calibration_qps'],plan['calibration_seeds'],variant['quantile'])
    return dict(outcome,signature=target,sources=sources,variant=variant['id'])
