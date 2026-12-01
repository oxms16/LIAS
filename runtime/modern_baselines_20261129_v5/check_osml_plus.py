"""Exercise real pretrained A/B/C and author manager methods on labeled fixtures."""
import hashlib
import json
from pathlib import Path
from osml_plus_adapter import OSMLPlus

ROOT=Path(__file__).resolve().parent


def main():
    policy=OSMLPlus(seed=7721,mb_per_way=1.25)
    calls=[];cores,ways=3,8
    # Synthetic plumbing checks, never presented as experimental measurements.
    for index,p99 in enumerate([8.,25.,30.,35.,40.,5.,4.,3.,2.,2.]):
        features=dict(CPU_Utilization=200.,Frequency=2200.,IPC=1.1,Misses=60000.,
                      MBL=800.,Virt_Memory=1e9,Res_Memory=1e8,
                      Allocated_Cache=ways*1.25,Allocated_Core=cores,
                      MBL_N=1000.,Allocated_Cache_N=10.,Allocated_Core_N=4.)
        result=policy.observe(features,p99,cores,ways,f'synthetic-{index}','synthetic_wiring_fixture_not_hardware')
        assert 1<=result['target_cores']<=6 and 1<=result['target_ways']<=12
        calls.append(result);cores,ways=result['target_cores'],result['target_ways']
    assert policy.actor.calls>0
    assert any(row['branch']=='author_C_actor_and_B_prediction' and row['last_author_action']['predicted_QoS'] is not None for row in calls)
    assert policy.metadata['models']['A']['actual_weights_restored']
    assert policy.metadata['models']['B']['actual_weights_restored']
    assert policy.metadata['models']['C']['actual_weights_restored']
    try:policy.observe({},10.,3,8,'missing','fixture')
    except ValueError:pass
    else:raise AssertionError('Missing real telemetry silently accepted')
    record=dict(passed=True,hardware_verified=False,synthetic=True,actor_calls=policy.actor.calls,
                trace=calls,variant=policy.metadata['variant'],
                graph_equivalence={k:v['reference_graph_max_absolute_error'] for k,v in policy.metadata['models'].items()},
                source_sha256={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                               for name in ['osml_plus_adapter.py','export_osml_plus.py','check_osml_plus.py']})
    (ROOT/'osml_plus_offline_identity.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in record.items() if k not in ('trace','source_sha256')}))


if __name__=='__main__':main()
