"""Read-only raw/formula/ticket/budget/learning audit after native I/C short cases."""
import argparse
from collections import deque
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import numpy as np

BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
from common_io import read,sha,save
from collector_support import scope_usage
from rf_inference import FrozenRF


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--check-ready',action='store_true');args=parser.parse_args()
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    gate=read(BASE/'offline_qualification.json')
    assert gate['passed'] and gate['source_manifest_sha256']==sha(BASE/'source_manifest.json')
    assert sha(BASE/'model_arrays.npz')==read(BASE/'model_identity.json')['array_sha256']
    if args.check_ready:
        assert (BASE/'runs').is_dir()
        assert (BASE/'assets_application/xapian/xapian_integrated').is_file()
        assert (BASE/'tools/numpy_2_2_6').is_dir()
        print('READY: source/model/offline gates and paths passed; no hardware started')
        return
    status=read(BASE/'batch/exit.json');assert status['passed'] and status['completed']==len(read(BASE/'plan.json')['cases'])
    adapter=read(BASE/'adapter.json');model=FrozenRF(BASE/'model_arrays.npz');checked=[]
    for case in read(BASE/'plan.json')['cases']:
        out=BASE/'runs'/case['name'];result=read(out/'result.json');admin=read(out/'admin_result.json')
        assert result['passed'] and result['owned_processes_exited']
        assert admin['passed'] and admin['cleanup_passed'] and admin['root_schemata_unchanged']
        assert scope_usage(out)['passed']
        raw=(out/'lats.bin').read_bytes();assert len(raw)%24==0
        records=list(struct.iter_unpack('<QQQ',raw));assert len(records)==result['measurement_records']
        assert abs(len(records)-case['expected_records'])<=9 and all(q+s==t and t>0 for q,s,t in records)
        assert max(t for q,s,t in records)<=(result['duration_seconds']+1)*1e9
        assert sorted(t for q,s,t in records)[math.ceil(.99*len(records))-1]==result['p99_ns']
        rows=[json.loads(line) for line in (out/'frames.jsonl').read_text().splitlines()]
        assert [r['stream_frame_id'] for r in rows]==list(range(len(rows)))
        history=deque(maxlen=20);formula_checks=half_checks=0
        for row in rows:
            if row.get('half_iie',{}).get('iie') is not None:
                terms=[]
                for event in adapter['iie_features']:
                    mean=math.fsum(previous[event] for previous in history)/20
                    if mean>0:terms.append(abs((row['rates'][event]-mean)/mean))
                assert math.isclose(math.fsum(terms)/len(terms),row['half_iie']['iie'],rel_tol=1e-10,abs_tol=1e-10)
                half_checks+=1
            if 'signals' in row:
                if 'paired_frame_id' in row:
                    first=rows[row['paired_frame_id']];duration=first['interval_seconds']+row['interval_seconds']
                    rates={e:(first['events'][e]['count']+row['events'][e]['count'])/duration for e in row['rates']}
                else:rates=row['rates']
                if len(history)==20:
                    terms=[]
                    for event in adapter['iie_features']:
                        mean=math.fsum(previous[event] for previous in history)/20
                        if mean>0:terms.append(abs((rates[event]-mean)/mean))
                    assert math.isclose(math.fsum(terms)/len(terms),row['signals']['iie'],rel_tol=1e-10,abs_tol=1e-10)
                    formula_checks+=1
                else:assert row['signals']['iie'] is None
                history.append(rates)
        tickets={r['joint']['ticket']['id']:r for r in rows if r.get('joint',{}).get('ticket') is not None}
        predictions={r['ticket_id']:r for r in read(out/'RF_results.json')}
        decisions=read(out/'decisions.json');actions=read(out/'actions.json')
        assert len(actions)==len(admin['actions'])==result['actions']
        for decision in decisions:
            ticket=decision['ticket'];source=tickets[ticket['id']]
            assert source['joint']['ticket']==ticket and ticket['action_role']=='counter_triggered'
            policy=source['joint']['policy'];channels=source['source_detectors']
            if case['mode']=='I':assert not ticket['needs_rf'] and ticket['iie_branch'] and policy['alarm']
            else:
                a=channels['stall2_per_instruction'].get('alarm',False);e=channels['original10'].get('alarm',False)
                internal=policy['state']
                assert ticket['eie_branch']==bool(a or (e and internal is False))
                assert ticket['iie_branch']==(internal is True)
            rf=decision['prediction']
            if ticket['needs_rf']:
                item=predictions[ticket['id']];frame=rows[item['frame_id']]
                assert frame['kind']=='rf' and frame['valid'] and frame['full_interval']
                assert item['sample_begin']>=ticket['trigger_observed_seconds']
                assert item['input_vector']==[round(frame['events'][e]['count']) for e in item['features']]
                pred,probability,votes=model.infer([item['input_vector']])
                assert int(pred[0])==rf==item['prediction']
                assert np.array_equal(probability[0],item['probabilities'])
            else:assert rf is None and ticket['id'] not in predictions
            cpu=max(1 if ticket['iie_branch'] else 0,(1 if ticket['growth']<1 else 2) if rf==1 else 0)
            cache=(2 if ticket['growth']<1 else 4) if rf in (2,3) else 0
            resolved=decision['resolved']
            assert resolved['requested_cpu_step']==cpu and resolved['requested_way_step']==cache
            assert resolved['to_cores']==min(3,ticket['from_cores']+cpu)
            assert resolved['to_ways']==min(12,ticket['from_ways']+cache)
            if ticket['needs_rf']:assert not resolved['rf0_fallback_used']
        for action in actions:
            assert action['verified'] and action['changes_resources'] and action['id'] in tickets
            response=action['readback'];lc=set(response['lc_cpus']);be=set(response['BE_cpus'])
            assert not lc&be and lc|be=={44,45,46,47} and len(lc)<=3 and len(be)>=1
            lm,bm=int(response['lc_mask'],16),int(response['BE_mask'],16)
            assert not lm&bm and lm|bm==0xffff and lm.bit_count()<=12 and bm.bit_count()>=4
            assert len(response['application_tids'])==10
        state=read(out/'policy.json')['active_iie'];tau=state['tau0'];complete=0
        for epoch in state['epochs']:
            assert math.isclose(epoch['tau_before'],tau,rel_tol=1e-10)
            if len(epoch['fit'])==10:
                candidate=float(np.quantile([f['value'] for f in epoch['fit']],.95));complete+=1
                assert math.isclose(candidate,epoch['candidate_tau'],rel_tol=1e-10)
                for fitted in epoch['fit']:
                    frame=rows[fitted['frame_id']]
                    assert frame['half_policy']['fit_member'] and .4<=frame['interval_seconds']<=.75
                    assert frame['begin_seconds']>=epoch['verified_seconds']
                for update in epoch['tau_updates']:
                    assert math.isclose(update['before'],tau,rel_tol=1e-10)
                    tau=.5*tau+.5*candidate;assert math.isclose(tau,update['after'],rel_tol=1e-10)
            else:assert not epoch['tau_updates']
        assert math.isclose(tau,state['tau'],rel_tol=1e-10)
        assert complete==result['complete_learning_epochs']
        checked.append(dict(case=case['name'],measurement_records=len(records),RF_calls=len(predictions),actions=len(actions),
            main_formula_checks=formula_checks,half_formula_checks=half_checks,complete_learning_epochs=complete,
            counter_triggered_closedloop_qualified=result['counter_triggered_closedloop_qualified'],
            hashes={str(p.relative_to(BASE)):sha(p) for p in out.rglob('*') if p.is_file()}))
    record=dict(passed=True,cases=checked,source_manifest_sha256=sha(BASE/'source_manifest.json'),
                counter_triggered_closedloop_qualified=all(c['counter_triggered_closedloop_qualified'] for c in checked),
                formal_evaluation_started=False)
    save(BASE/'batch_qualification.json',record)
    print(json.dumps({key:value for key,value in record.items() if key!='cases'},indent=2))


if __name__=='__main__':main()
