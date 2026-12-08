"""Per-run audits and unbiased inclusion for paired formal S/I/C runs."""
import math
from collections import deque
from pathlib import Path
import re
import struct
from statistics import stdev
import numpy as np
from common_io import BASE,read,sha,save
from collector_support import scope_usage
from productive_BE import parse_completed_FM
from rf_inference import FrozenRF


def audit_case(case):
    out=BASE/'runs'/case['name'];result=read(out/'result.json');admin=read(out/'admin_result.json')
    assert result['passed'] and result['owned_processes_exited']
    assert admin['passed'] and admin['cleanup_passed'] and admin['root_schemata_unchanged']
    assert read(out/'spec.json')['source_manifest_sha256']==sha(BASE/'source_manifest.json')
    assert result['formal_evaluation']
    assert scope_usage(out)['passed']
    raw=(out/'lats.bin').read_bytes();assert len(raw)%24==0
    triples=list(struct.iter_unpack('<QQQ',raw));assert abs(len(triples)-case['expected_records'])<=9
    assert len(triples)==result['measurement_records'] and all(q+s==t and t>0 for q,s,t in triples)
    assert sorted(t for q,s,t in triples)[math.ceil(.99*len(triples))-1]==result['p99_ns']
    assert max(t for q,s,t in triples)<=(result['duration_seconds']+1)*1e9
    records=[__import__('json').loads(line) for line in (out/'frames.jsonl').read_text().splitlines()]
    assert [r['stream_frame_id'] for r in records]==list(range(len(records)))
    full=[r for r in records if r['full_interval']]
    assert full and sum(r['valid'] for r in full)/len(full)>=.9
    # Independently tie valid JSON frames to the raw, unit-bearing perf output.
    sessions=read(out/'sessions.json');raw_checks=0
    for index,session in enumerate(sessions):
        frames={}
        for line in (out/session['folder']/'events.csv').read_text().splitlines():
            fields=line.split(';')
            if len(fields)<6 or fields[3] not in session['events']:continue
            try:count=float(fields[1]);percent=float(fields[5])
            except ValueError:continue
            if fields[2]=='msec':count*=1e6
            elif fields[2]=='usec':count*=1e3
            frames.setdefault(float(fields[0]),{})[fields[3]]=(count,percent)
        for row in [r for r in records if r['segment']==index and r['valid']]:
            end=row['end_seconds']-session['launch_return_seconds']
            key=min(frames,key=lambda value:abs(value-end));assert abs(key-end)<1e-8
            assert set(frames[key])==set(session['events'])
            for event,(count,percent) in frames[key].items():
                assert percent>=10 and count>=0 and math.isfinite(count)
                assert math.isclose(count,row['events'][event]['count'],rel_tol=1e-12,abs_tol=1e-9)
            raw_checks+=1
    history=deque(maxlen=20);ewma=None;window=deque(maxlen=20);formula_checks=half_checks=0
    adapter=read(BASE/'adapter.json')
    def relative(rates,features):
        terms=[]
        for event in features:
            mean=math.fsum(previous[event] for previous in history)/20
            if mean>0:terms.append(abs((rates[event]-mean)/mean))
        return math.fsum(terms)/len(terms) if terms else None
    def close(actual,expected):
        if expected is None:assert actual is None
        else:assert math.isclose(actual,expected,rel_tol=1e-10,abs_tol=1e-10)
    for row in records:
        if row.get('half_iie',{}).get('iie') is not None:
            assert len(history)==20
            close(row['half_iie']['iie'],relative(row['rates'],adapter['iie_features']));half_checks+=1
        if 'signals' not in row:continue
        observed=row['signals']
        if observed['state']=='invalid':continue
        if 'paired_frame_id' in row:
            first=records[row['paired_frame_id']]
            assert first['segment']==row['segment'] and first['valid'] and row['valid']
            assert abs(first['end_seconds']-row['begin_seconds'])<=.05
            seconds=first['interval_seconds']+row['interval_seconds']
            rates={event:(first['events'][event]['count']+row['events'][event]['count'])/seconds for event in row['rates']}
        else:rates=row['rates']
        assert rates and all(math.isfinite(value) and value>=0 for value in rates.values())
        if len(history)==20:
            close(observed['iie'],relative(rates,adapter['iie_features']))
            raw_eie=relative(rates,adapter['eie_features']);close(observed['raw_eie'],raw_eie)
            ewma=raw_eie if ewma is None else .3*raw_eie+.7*ewma;window.append(ewma)
            close(observed['eie'],ewma)
            ucl=math.fsum(window)/20+3*math.sqrt(.3/1.7)*stdev(window) if len(window)==20 else None
            close(observed['ucl'],ucl);formula_checks+=1
        else:assert observed['iie'] is None
        history.append(rates)
    assert formula_checks>=20
    predictions=read(out/'RF_results.json');decisions=read(out/'decisions.json');actions=read(out/'actions.json')
    assert len(actions)==len(admin['actions'])==result['actions']
    if case['mode']=='S':
        assert not predictions and not actions and not decisions
        assert not list(out.glob('request_*.json'))
        assert all(r.get('joint',{}).get('ticket') is None for r in records)
        for sample in read(out/'thread_cpu_observations.json'):
            assert all(thread['allowed_cpus']=='44-45' for thread in sample['threads'])
    if case['mode']=='I':assert not predictions
    forest=FrozenRF(BASE/'model_arrays.npz')
    by_id={r['ticket_id']:r for r in predictions}
    tickets={r['joint']['ticket']['id']:r for r in records if r.get('joint',{}).get('ticket') is not None}
    assert len(by_id)==len(predictions)
    for item in predictions:
        ticket=tickets[item['ticket_id']]['joint']['ticket'];frame=records[item['frame_id']]
        assert ticket['needs_rf'] and frame['kind']=='rf' and frame['valid'] and frame['full_interval']
        assert item['sample_begin']>=ticket['trigger_observed_seconds']
        assert item['input_vector']==[round(frame['events'][e]['count']) for e in item['features']]
        pred,probability,votes=forest.infer([item['input_vector']])
        assert int(pred[0])==item['prediction'] and np.array_equal(probability[0],item['probabilities'])
    for decision in decisions:
        ticket=decision['ticket'];source=tickets[ticket['id']]
        assert source['joint']['ticket']==ticket and ticket['action_role']=='counter_triggered'
        state=source['joint']['policy']['state'];channels=source['source_detectors']
        if case['mode']=='I':assert ticket['iie_branch'] and state is True and not ticket['needs_rf']
        else:
            a=channels['stall2_per_instruction'].get('alarm',False);e=channels['original10'].get('alarm',False)
            assert ticket['eie_branch']==bool(a or (e and state is False))
            assert ticket['iie_branch']==(state is True)
        rf=decision['prediction']
        if ticket['needs_rf']:
            item=by_id[ticket['id']];frame=records[item['frame_id']]
            assert frame['kind']=='rf' and frame['valid'] and frame['full_interval']
            assert item['sample_begin']>=ticket['trigger_observed_seconds']
            assert item['input_vector']==[round(frame['events'][e]['count']) for e in item['features']]
            pred,probability,votes=forest.infer([item['input_vector']])
            assert int(pred[0])==rf and np.array_equal(probability[0],item['probabilities'])
        else:assert rf is None and ticket['id'] not in by_id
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
        assert not lm&bm and lm|bm==0xffff and bm.bit_count()>=4
        assert len(response['application_tids'])==10
    censored=read(out/'terminal_censored_decisions.json')
    resolved_ids={d['ticket']['id'] for d in decisions};censored_ids={d['ticket']['id'] for d in censored}
    assert not resolved_ids&censored_ids and resolved_ids|censored_ids==set(tickets)
    for item in censored:
        assert case['mode']!='S' and item['normal_LC_completion'] and not item['resource_action_applied']
        assert item['reason'] in {'LC_completed_before_resource_request','LC_completed_before_actuator','LC_completed_during_RF_observation'}
        assert tickets[item['ticket']['id']]['joint']['ticket']==item['ticket']
        assert item['ticket']['id'] not in {a['id'] for a in actions}
    state=read(out/'policy.json')['active_iie'];tau=state['tau0']
    for epoch in state['epochs']:
        assert math.isclose(epoch['tau_before'],tau,rel_tol=1e-10)
        if len(epoch['fit'])==10:
            candidate=float(np.quantile([f['value'] for f in epoch['fit']],.95))
            assert math.isclose(candidate,epoch['candidate_tau'],rel_tol=1e-10)
            for fitted in epoch['fit']:
                frame=records[fitted['frame_id']]
                assert frame['half_policy']['fit_member'] and .4<=frame['interval_seconds']<=.75
                assert frame['begin_seconds']>=epoch['verified_seconds']
            for update in epoch['tau_updates']:
                assert math.isclose(update['before'],tau,rel_tol=1e-10)
                tau=.5*tau+.5*candidate;assert math.isclose(tau,update['after'],rel_tol=1e-10)
        else:assert not epoch['tau_updates']
    assert math.isclose(tau,state['tau'],rel_tol=1e-10)
    metrics,seconds=parse_completed_FM((out/'BE.log').read_text())
    assert read(out/'BE_startup_check.json')['passed']
    work=read(out/'BE_work.json');assert math.isclose(work['throughput'],250000/seconds,rel_tol=1e-12)
    for observation in read(out/'BE_observations.json'):
        pool=set(observation['cpuset_cpus']);assert pool and pool<={46,47}
        if case['mode']=='S':assert pool=={46,47}
        assert all(task['allowed_cpus'] and set(task['allowed_cpus'])<=pool for task in observation['tasks'])
    origin=read(out/'time_origin.json')['monotonic_seconds'];ROI=read(out/'reports.json')[0]['observed_seconds']
    begin=metrics['begin_monotonic_ns']/1e9-origin;end=metrics['end_monotonic_ns']/1e9-origin
    overlap=max(0.,min(end,result['LC_exit_seconds_observed'])-max(begin,ROI))
    assert math.isclose(overlap,work['LC_ROI_overlap_seconds'],abs_tol=1e-8)
    full_overlap=begin>=ROI and end<=result['LC_exit_seconds_observed']
    # No acceptance condition on action count, RF call count or achieved QoS.
    record=dict(passed=True,case=case['name'],mode=case['mode'],seed=case['seed'],
        measurement_records=len(triples),P99_ms=result['p99_ns']/1e6,
        BE_transactions=250000,BE_wall_seconds=seconds,BE_throughput=250000/seconds,
        BE_full_LC_overlap=full_overlap,BE_overlap_fraction=overlap/seconds,
        RF_calls=len(predictions),actions=len(actions),terminal_censored_decisions=len(censored),
        raw_frame_checks=raw_checks,main_formula_checks=formula_checks,half_formula_checks=half_checks,
        source_manifest_sha256=sha(BASE/'source_manifest.json'),
        artifact_hashes={str(p.relative_to(out)):sha(p) for p in out.rglob('*') if p.is_file()})
    save(BASE/'audits'/(case['name']+'.json'),record)
    return record
