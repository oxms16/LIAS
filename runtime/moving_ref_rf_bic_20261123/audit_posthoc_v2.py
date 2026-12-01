"""Independent raw, formula, RF, action and sampling audit for moving-reference B/I/C."""
import argparse
import json
import math
from pathlib import Path
from statistics import stdev

import numpy as np

from design import APP_NAME, HERE, cases, parameters, read, save, sha
from reference import equal, raw_sessions
from rf_inference import FrozenRF
from sampling import complete_pair, counter_rates


def jsonl(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def formula_and_sampling(frames, reports, actions, p):
    features = list(dict.fromkeys(p['eie_features'] + p['iie_features']))
    events = list(dict.fromkeys(features + p['auxiliary_events']))
    reference = []
    smoothed = []
    previous_eie = None
    pair = None
    action_index = 0
    last_action = None
    processed = 0
    half_values = 0
    retroactive_reports = []
    for f in frames:
        if f['kind'] != 'main' or not f['eligible_roi'] or f['suppress_detector']:
            continue
        while action_index < len(actions) and actions[action_index]['verified_seconds'] <= f['begin_seconds']:
            last_action = actions[action_index]['verified_seconds']
            action_index += 1
        if f['interval_seconds'] < .75:
            if 'half_iie' not in f:
                continue
            half = f['half_iie']
            if len(reference) == p['baseline_frames'] and f['valid']:
                means = {k:sum(row[k] for row in reference)/len(reference) for k in features}
                terms = {k:(f['rates'][k]-means[k])/means[k] for k in p['iie_features'] if means[k] > 0}
                value = sum(map(abs,terms.values()))/len(terms) if terms else None
                assert equal(half['iie'],value) and equal(half.get('iie_terms',{}),terms)
                if value is not None:half_values += 1
            if pair is not None and complete_pair(pair,f):
                combined = dict(f,begin_seconds=pair['begin_seconds'],rates=counter_rates([pair,f],events))
                pair = None
            else:
                pair = f if f['valid'] and f['full_interval'] else None
                continue
        else:
            combined = f
            pair = None
        if 'signals' not in f:
            continue
        signal = f['signals']
        rates = combined['rates']
        if len(reference) == p['baseline_frames'] and rates is not None and all(k in rates for k in features):
            means = {k:sum(row[k] for row in reference)/len(reference) for k in features}
            assert equal(signal['reference'],means)
            eie_terms = {k:(rates[k]-means[k])/means[k] for k in p['eie_features'] if means[k] > 0}
            iie_terms = {k:(rates[k]-means[k])/means[k] for k in p['iie_features'] if means[k] > 0}
            assert equal(signal['eie_terms'],eie_terms) and equal(signal['iie_terms'],iie_terms)
            raw = sum(map(abs,eie_terms.values()))/len(eie_terms) if eie_terms else None
            iie = sum(map(abs,iie_terms.values()))/len(iie_terms) if iie_terms else None
            assert equal(signal['raw_eie'],raw) and equal(signal['iie'],iie)
            if raw is not None:
                previous_eie = raw if previous_eie is None else p['alpha']*raw+(1-p['alpha'])*previous_eie
                smoothed.append(previous_eie)
                window = smoothed[-p['ucl_window']:]
                ucl = (sum(window)/len(window)+p['ucl_L']*math.sqrt(p['alpha']/(2-p['alpha']))*stdev(window)
                       if len(window) == p['ucl_window'] else None)
                assert equal(signal['eie'],previous_eie) and equal(signal['ucl'],ucl)
        elif signal['state'] == 'observed':
            raise AssertionError('Observed signal without a full preceding reference')
        report = next((r for r in reversed(reports) if r['observed_seconds'] <= combined['end_seconds']),None)
        eligible = bool(rates is not None and report is not None and report['completed_since_last_report']>0
                        and combined['begin_seconds'] < report['observed_seconds'] <= combined['end_seconds']
                        and report['p99_ms'] <= 10 and (last_action is None or
                        combined['begin_seconds'] >= last_action and report['observed_seconds'] >= last_action+1))
        recorded = signal.get('stable_admitted',eligible)
        if recorded and not eligible:
            raise AssertionError('Online reference admitted a frame without a qualifying final report')
        if eligible and not recorded:
            # The reporter stamps a report before parsing and appending it. A
            # late append can make a final report look available to this frame.
            # Verify the emitted moving means against actual causal admissions.
            retroactive_reports.append(dict(frame_id=f['stream_frame_id'],
                                            frame_end=combined['end_seconds'],
                                            online_observed=f['observed_seconds'],
                                            final_report_time=report['observed_seconds']))
        if recorded:
            reference.append(rates)
            reference = reference[-p['baseline_frames']:]
        processed += 1
    return processed,half_values,retroactive_reports


def audit(root, local=False):
    protocol = read(root/'protocol.json')
    assert protocol['cases'] == cases(protocol['phase'])
    frozen = read(root/'manifest.json')['source_identities']
    for name,digest in frozen['new_sources'].items():
        assert sha(root/'source_snapshot'/name) == digest
        if not local:assert sha(HERE/name) == digest
    assert read(root/'batch_summary.json')['all_passed']
    assert read(root/'final_state_audit.json')['passed']
    model = FrozenRF(root/'source_snapshot/models'/APP_NAME/'rf_arrays.npz')
    records = []
    for c in protocol['cases']:
        folder = root/c['id']
        result = read(folder/'summary.json')
        assert result['status']=='passed' and all(result['checks'].values()) and result['failure'] is None
        assert result['case']==c and read(folder/'effective_protocol.json')==parameters(c)
        raw = np.fromfile(folder/'captured/lats.bin',dtype=np.uint64).reshape(-1,3)
        assert len(raw)==result['requests'] and abs(len(raw)-c['expected_requests'])<=9
        assert sha(folder/'captured/lats.bin')==result['latency_sha256']
        assert equal(float(np.percentile(raw[:,2],99))/1e6,result['pooled_p99_ms'])
        frames = jsonl(folder/'frames.jsonl')
        reports = read(folder/'reports.json')
        actions = read(folder/'actions.json')
        assert actions==result['actions']
        assert [f['stream_frame_id'] for f in frames]==list(range(len(frames)))
        processed,half_values,retroactive = formula_and_sampling(frames,reports,actions,parameters(c))
        sessions = read(folder/'sessions.json')
        raw_count = raw_sessions(folder,frames,sessions,parameters(c))
        raw_count += raw_sessions(folder,read(folder/'imc_frames.json'),[read(folder/'imc_session.json')],
                                  {**parameters(c),'minimum_runtime_percent':90.})
        if c['external'] not in ('none','cpu'):
            raw_count += raw_sessions(folder,read(folder/'worker_frames.json'),[read(folder/'worker_session.json')],parameters(c))
        rf_rows=[f for f in frames if f['kind']=='rf' and f['valid'] and f['full_interval']]
        for rf in result['RF_predictions']:
            matches=[f for f in rf_rows if equal(f['begin_seconds'],rf['sample_begin_seconds'])
                     and equal(f['end_seconds'],rf['sample_end_seconds'])]
            assert len(matches)==1 and rf['features']==read(folder/'manifest.json')['RF_features_order']
            vector=[round(matches[0]['events'][event]['count']) for event in rf['features']]
            assert vector==rf['input_vector']
            prediction,probabilities,votes=model.infer([vector])
            assert int(prediction[0])==rf['prediction'] and np.allclose(probabilities[0],rf['probabilities'])
            assert votes[0].tolist()==rf['votes']
        epochs=read(folder/'policy_parameters.json')['active_iie']['epochs']
        if c['mode']=='B':assert not epochs
        if c['mode']=='I':assert not result['RF_predictions']
        if c['mode'] in ('I','C'):
            assert len(epochs)==len(actions)
            for epoch in epochs:
                fit=epoch['fit']
                assert len(fit)<=10
                assert all(.4<=sample['end']-sample['begin']<=.75 for sample in fit)
                if len(fit)==10:
                    candidate=float(np.quantile([x['value'] for x in fit],.95))
                    assert equal(candidate,epoch['candidate_tau'])
                    assert equal(epoch['tau_updates'][0]['after'],.5*epoch['tau_before']+.5*candidate)
        for action in actions:
            assert action['verified'] and action['action_role']=='counter_triggered'
            assert action['trigger_end_seconds']<=action['start_seconds']<=action['verified_seconds']
        restored=result['restoration']
        assert all(restored['files'].values()) and all(v for k,v in restored.items() if k!='files')
        records.append(dict(case=c['id'],requests=len(raw),main_observations=processed,
                            half_iie_values=half_values,raw_perf_frames=raw_count,
                            RF_calls=len(result['RF_predictions']),actions=len(actions),
                            retroactive_qualification_count=len(retroactive),
                            retroactive_qualification_frames=retroactive))
    totals={key:sum(row[key] for row in records) for key in records[0]
            if key not in ('case','retroactive_qualification_frames')}
    return dict(passed=True,audit_version='posthoc-v2-causal-reference-admission',runs=records,totals=totals)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--local',action='store_true')
    args=parser.parse_args()
    assert not args.out.exists()
    answer=audit(args.root.resolve(),args.local)
    save(args.out,answer)
    print(json.dumps({'passed':True,**answer['totals']}))
