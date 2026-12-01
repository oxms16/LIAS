"""Read-only independent formulas, causal trigger checks and fresh RF replay."""
import argparse
import json
import math
import pickle
from collections import deque
from pathlib import Path
import numpy as np
from common import MODEL,RF_FEATURES,identities,save,sha


def close(a,b):
    return math.isclose(float(a),float(b),rel_tol=1e-12,abs_tol=1e-12)


def audit(root):
    p=json.loads((root/'protocol.json').read_text());manifest=json.loads((root/'manifest.json').read_text())
    checks={'source_identity':identities()==manifest['source_identities']};runs=[]
    with MODEL.open('rb') as f:model=pickle.load(f)
    for case in p['cases']:
        d=root/case['id'];r=json.loads((d/'summary.json').read_text())
        raw=np.fromfile(d/'captured/lats.bin',dtype=np.uint64)
        if r['status']!='passed':raise RuntimeError('Do not silently audit only favorable passed subset')
        assert raw.size%3==0 and raw.size//3==r['requests']
        assert sha(d/'captured/lats.bin')==r['latency_sha256'] and sha(d/'captured/lats.bin')!=sha(d/'original_app_files/lats.bin')
        assert close(np.percentile(raw.reshape(-1,3)[:,2],99)/1e6,r['pooled_p99_ms'])
        if 'maximum_report_poll_gap_seconds' in p:
            stats=json.loads((d/'reporter_stats.json').read_text())
            times=stats['poll_times_seconds']
            assert len(times)==stats['polls'] and stats['independent_from_control'] and stats['error'] is None
            observed_max=max(np.diff(times),default=0.)
            assert close(observed_max,stats['maximum_poll_gap_seconds']) and observed_max<=p['maximum_report_poll_gap_seconds']
            reports=json.loads((d/'reports.json').read_text())
            samples=[json.loads(x) for x in (d/'report_samples.jsonl').read_text().splitlines()]
            assert reports==samples and len(reports)==r['report_count']
            high=[x for x in reports if x['observed_seconds']>=r['qps_write_seconds']+p['phase_guard_seconds']]
            assert len(high)==r['high_report_count']
            for target in p['reference_qos_ms']:
                assert close(sum(x['p99_ms']>target for x in high)/len(high),r[f'high_violation_ratio_{target}ms'])
        frames=[json.loads(x) for x in (d/'frames.jsonl').read_text().splitlines()]
        features=list(dict.fromkeys(p['eie_features']+p['iie_features']))
        history=[];baseline=None;window=deque(maxlen=p['ucl_window']);z=None;replayed=0
        processed=[f for f in frames if 'signals' in f]
        for f in processed:
            s=f['signals']
            if not f['valid']:
                assert s['state']=='invalid';continue
            rates=f['rates']
            if baseline is None:
                history.append([rates[k] for k in features])
                if len(history)<p['baseline_frames']:
                    assert s['state']=='fitting';continue
                baseline=dict(zip(features,np.asarray(history).mean(axis=0)))
                assert s['state']=='baseline_ready' and all(close(s['baseline'][k],v) for k,v in baseline.items())
                continue
            terms={k:(rates[k]-baseline[k])/max(baseline[k],p['floor_native_units_per_second']) for k in features}
            raw_eie=float(np.mean([abs(terms[k]) for k in p['eie_features']]))
            z=raw_eie if z is None else p['alpha']*raw_eie+(1-p['alpha'])*z
            window.append(raw_eie)
            ucl=float(np.mean(window)+p['ucl_L']*(np.std(window,ddof=0)+1e-6)*np.sqrt(p['alpha']/(2-p['alpha'])))
            iie=float(np.mean([terms[k] for k in p['iie_features']]))
            assert s['state']=='observed' and all(close(s[k],v) for k,v in [('raw_eie',raw_eie),('eie',z),('ucl',ucl),('iie',iie)])
            assert all(close(s['terms'][k],v) for k,v in terms.items())
            replayed+=1
        rf_replayed=0
        for pred_path in sorted(d.glob('rf_*/prediction.json')):
            pred=json.loads(pred_path.read_text());rf_frames=[f for f in frames if f['kind']=='rf' and f['valid'] and close(f['end_seconds'],pred['sample_end_seconds'])]
            assert len(rf_frames)==1
            vector=[round(rf_frames[0]['events'][k]['count']) for k in RF_FEATURES]
            assert pred['input_vector']==vector and pred['prediction']==int(model.predict(np.asarray([vector]))[0])
            rf_replayed+=1
        assert rf_replayed==r['RF_calls']
        gaps=json.loads((d/'RF_gaps.json').read_text())
        actions=r['actions']
        for action in actions:
            pos=next(i for i,f in enumerate(processed) if f.get('ticket',{}).get('id')==action['id'])
            previous=processed[max(0,pos-p['consecutive']+1):pos+1]
            assert len(previous)==p['consecutive'] and all(f['valid'] and f['signals']['state']=='observed' for f in previous)
            assert action['start_seconds']>=action['trigger_end_seconds'] and action['verified_seconds']>=action['start_seconds']
            # No RF pause may fall between the consecutive evidence intervals.
            assert not any(g['start_seconds']<previous[-1]['end_seconds'] and g['end_seconds']>previous[0]['begin_seconds'] for g in gaps)
            if action['eie_branch']:
                assert case['mode']!='I'
                assert all(f['signals']['eie']>(p['fixed_T'] if case['mode']=='A' else f['signals']['ucl']) for f in previous)
                rf=action['RF'];assert rf is not None and rf['sample_begin_seconds']>=action['trigger_end_seconds']
                assert action['start_seconds']>=rf['returned_seconds']
            if action['iie_branch']:
                assert case['mode'] in ['C','I'] and all(f['signals']['iie']>r['tau'] for f in previous)
            target=action['partition'];lc=int(target['lc_mask'],16);be=int(target['be_mask'],16)
            assert not lc&be and lc|be==(1<<20)-1 and lc.bit_count()==action['to_ways']
            assert action['to_cores']<=p['max_cores'] and action['to_ways']<=p['max_ways']
        if case['mode']=='I':assert not gaps and not r['RF_calls'] and not any(a['eie_branch'] for a in actions)
        driver=json.loads((d/'driver_events.json').read_text())
        assert all(e['start_seconds']-e['roi_seconds']-e['scheduled_roi_seconds']<=p['maximum_driver_start_lateness_seconds'] for e in driver)
        runs.append({'case':case['id'],'requests':r['requests'],'exact_count':r['exact_count_match'],
                     'independent_formula_frames':replayed,'RF_vectors_replayed':rf_replayed,
                     'actual_causal_actions':len(actions),'restoration_passed':r['checks']['restored']})
    checks['all_run_raw_formulas_fresh_RF_and_causal_actions']=True
    return {'passed':all(checks.values()),'checks':checks,'runs':runs,'audit_source_sha256':sha(__file__),
            'scope':'independent formula/raw/cause-order evidence audit; not proof of source classification accuracy or final policy generalization'}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    if a.out.exists():raise FileExistsError('Refuse overwrite')
    result=audit(a.root.resolve());save(a.out,result);print(json.dumps(result))
