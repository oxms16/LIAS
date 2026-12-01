"""Current-formula replay with independent calibration and all-event scoring.

Input JSON: {calibration:[{folder,qps,seed,start,end}],
evaluation:[{folder,seed,profile,qps_events:[seconds],pressure_events:[seconds],
normal_windows:[[start,end]]}]}. Times use recorded monotonic run seconds.
Calibration/evaluation directories must be disjoint. No interpolated samples.
"""
import argparse
from bisect import bisect_right
import importlib.util
import json
import math
from pathlib import Path
from statistics import median
from protocol import SOURCE, FORMULA, read, write, sha
from calibrate import select

spec=importlib.util.spec_from_file_location('frozen_hyper_signals',SOURCE/'moving_signals.py')
signals=importlib.util.module_from_spec(spec);spec.loader.exec_module(signals)

def reconstruct(frames, reports, eie_features, v, qos_ms=10.):
    reference=signals.MovingReference([*eie_features,*v['iie_features']],20)
    detector=signals.EIE(v['window'],v['alpha'],v['scale'],v['eie_k'],absolute=True,ucl_source='smoothed')
    reports=sorted(reports,key=lambda r:r['observed_seconds'])
    times=[r['observed_seconds'] for r in reports]
    last=None;rows=[]
    for f in frames:
        if f['kind']!='main' or not f['eligible_roi'] or f['suppress_detector']:
            last=None;detector.streak=0;continue
        begin,end=f['begin_seconds'],f['end_seconds']
        valid=f['valid'] and f['full_interval'] and reference.valid(f['rates'])
        adjacent=last is not None and abs(begin-last)<=.05
        means=reference.means() if valid else None
        terms=signals.relative_deviations(f['rates'],means,eie_features) if means is not None else {}
        iie_terms=signals.relative_deviations(f['rates'],means,v['iie_features']) if means is not None else {}
        observed=f['observed_seconds']
        if not all(math.isfinite(x) for x in [begin,end,observed]) or not begin<end<=observed:
            raise ValueError('Invalid frame clock')
        if valid and abs((end-begin)-v['normal_ms']/1000)>.15*v['normal_ms']/1000:
            raise ValueError('Archive interval differs from planned actual sampling interval')
        eie=detector.update(terms,adjacent=adjacent)
        index=bisect_right(times,end)-1
        report=reports[index] if index>=0 else None
        admitted=valid and signals.admit_stable(f,report,qos_ms)
        rows.append(dict(begin=begin,end=end,observed=observed,valid=valid,adjacent=adjacent,
            iie=signals.average(iie_terms,absolute=True),eie=eie,admitted=admitted))
        if admitted:reference.admit(f['rates'])
        last=end if valid else None
    return rows

def iie_alarms(rows,tau,k):
    streak=0;edges=[]
    for r in rows:
        if not r['adjacent']:streak=0
        ready=r['iie'] is not None and r['eie']['ucl'] is not None
        streak=streak+1 if ready and r['iie']>tau else 0
        r['iie_ready']=ready
        if streak==k:edges.append(r['observed'])
    return edges

def score(rows, edges, events, normal_windows, channel):
    remaining=list(sorted(edges));matches=[]
    ready=lambda r:r['eie']['ucl'] is not None if channel=='eie' else r['iie_ready']
    for start in sorted(events):
        end=start+FORMULA['detection_deadline_s']
        coverage=sum(max(0.,min(end,r['end'])-max(start,r['begin'])) for r in rows if r['valid'] and ready(r))
        scorable=coverage >= FORMULA['minimum_detector_coverage']*(end-start)
        found=next((t for t in remaining if start<=t<=end),None) if scorable else None
        if found is not None:remaining.remove(found)
        matches.append(dict(onset=start,scorable=scorable,coverage_s=coverage,detected=found is not None,
                            delay_s=found-start if found is not None else None))
    exposure=0.;normal_alarms=0
    for start,end in normal_windows:
        normal_alarms+=sum(start<=t<end for t in edges)
        exposure+=sum(max(0.,min(end,r['end'])-max(start,r['begin'])) for r in rows if r['valid'] and ready(r))
    delays=[m['delay_s'] for m in matches if m['detected']]
    return dict(events=matches,events_total=len(matches),scorable=sum(m['scorable'] for m in matches),
        detections=len(delays),median_delay_s=median(delays) if delays else None,
        normal_alarms=normal_alarms,normal_valid_seconds=exposure,
        normal_alarms_per_hour=normal_alarms*3600/exposure if exposure else None,
        unmatched_alarms=len(remaining),all_alarm_times=edges)

def load(folder, *, calibration=False):
    result=read(folder/'summary.json')
    if result['status']!='passed' or result.get('actions') or (result.get('RF_calls',0) and not calibration):
        raise ValueError('Qualified fixed resources required; evaluation must have no RF interruptions')
    paths=[folder/name for name in ['frames.jsonl','reports.json','summary.json']]
    with paths[0].open(encoding='utf-8') as f:frames=[json.loads(line) for line in f]
    return frames,read(paths[1]),{str(p):sha(p) for p in paths}

def validate_index(index):
    cal={str(Path(c['folder']).resolve()) for c in index['calibration']}
    evaluation=[str(Path(c['folder']).resolve()) for c in index['evaluation']]
    if cal.intersection(evaluation) or len(evaluation)!=len(set(evaluation)):
        raise ValueError('Calibration/evaluation leakage or duplicate evaluation cases')
    if not index['calibration'] or not evaluation:raise ValueError('Empty index')
    if len({c['seed'] for c in index['calibration']})!=FORMULA['independent_calibration_repetitions']:
        raise ValueError('Exactly two independent calibration repetitions are required')
    for entry in index['evaluation']:
        windows=sorted(entry['normal_windows'])
        if any(a>=b for a,b in windows) or any(windows[i][1]>windows[i+1][0] for i in range(len(windows)-1)):
            raise ValueError('Normal windows must be positive and nonoverlapping')

def run(plan_path,index_path,out):
    plan=read(plan_path);index=read(index_path);validate_index(index)
    if plan['family']!='replay' or plan['formula']!=FORMULA:raise ValueError('Wrong replay protocol')
    if any(sha(SOURCE/name)!=digest for name,digest in plan['source_sha256'].items()):raise ValueError('Source changed')
    if sha(SOURCE/'models/xapian/model_identity.json')!=plan['model_identity_sha256']:raise ValueError('Feature metadata changed')
    model=read(SOURCE/'models/xapian/model_identity.json');results=[]
    # Load each physical trace once; archive memory is shared across configurations.
    data={c['folder']:load(Path(c['folder']),calibration=True) for c in index['calibration']}
    data.update({c['folder']:load(Path(c['folder'])) for c in index['evaluation']})
    for v in plan['variants']:
        calibration=[]
        for c in index['calibration']:
            frames,reports,_=data[c['folder']]
            rows=reconstruct(frames,reports,model['eie_features'],v)
            values=[r['iie'] for r in rows if r['iie'] is not None and c['start']<=r['begin'] and r['end']<=c['end']]
            observed=[r['p99_ms'] for r in reports if c['start']<=r['observed_seconds']<=c['end']]
            calibration.append(dict(qps=c['qps'],seed=c['seed'],status='passed',values=values,reports=observed))
        initial=select(calibration,sorted({c['qps'] for c in index['calibration']}),
                       sorted({c['seed'] for c in index['calibration']}),v['quantile'])
        tau=initial['tau']*v['tau_multiplier']
        for c in index['evaluation']:
            frames,reports,sources=data[c['folder']]
            rows=reconstruct(frames,reports,model['eie_features'],v)
            edges=iie_alarms(rows,tau,v['iie_k'])
            eie_edges=[r['observed'] for r in rows if r['eie']['new_alarm']]
            results.append(dict(variant=v['id'],case=c['folder'],seed=c['seed'],profile=c['profile'],
                calibration=initial,tau=tau,sources=sources,
                eie=score(rows,eie_edges,c['pressure_events'],c['normal_windows'],'eie'),
                iie=score(rows,edges,c['qps_events'],c['normal_windows'],'iie')))
    out.mkdir(parents=True,exist_ok=False)
    write(out/'replay_results.json',dict(plan_sha256=sha(plan_path),index_sha256=sha(index_path),
         calibration_archived_rf_calls={c['folder']:read(Path(c['folder'])/'summary.json').get('RF_calls',0) for c in index['calibration']},
         calibration_sources={c['folder']:data[c['folder']][2] for c in index['calibration']},
         results=results,scope='Offline development; no new closed-loop P99 or resource effects'))
    import csv
    scalar=[]
    for r in results:
        for channel in ['eie','iie']:
            scalar.append(dict(variant=r['variant'],case=r['case'],seed=r['seed'],profile=r['profile'],channel=channel,
                **{k:v for k,v in r[channel].items() if not isinstance(v,list)}))
    with (out/'per_case_metrics.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(scalar[0]));writer.writeheader();writer.writerows(scalar)
    print(out/'replay_results.json')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--index',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.plan,a.index,a.out)
