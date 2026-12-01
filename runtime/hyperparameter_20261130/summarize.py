"""All-run and paired metrics; no selective seeds or composite superiority score."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median
from protocol import read, write

def resource_seconds(result, field):
    last=result['roi_seconds'];end=result['LC_exit_seconds']
    value=3 if field=='cores' else 8
    total=0.
    for action in sorted(result['actions'],key=lambda a:a['verified_seconds']):
        t=action['verified_seconds']
        if not last<=t<=end:raise ValueError('Resource action outside monotonic ROI')
        total+=value*(t-last);value=action['to_'+field];last=t
    return total+value*(end-last)

def summarize(root,out):
    protocol=read(root/'protocol.json');rows=[];epochs=[]
    for case in protocol['cases']:
        folder=root/case['id'];path=folder/'summary.json'
        row=dict(case=case['id'],variant=case['variant']['id'],profile=case['profile'],seed=case['seed'],
                 status='missing',p99_ms=None,core_seconds=None,way_seconds=None,
                 high_phase_qos_violation_fraction=None,median_resume_s=None,censored_epochs=None)
        if path.exists():
            r=read(path);row['status']=r['status']
            row['p99_ms']=r['pooled_p99_ms']
            if r['roi_seconds'] is not None and r['LC_exit_seconds'] is not None:
                row['core_seconds']=resource_seconds(r,'cores');row['way_seconds']=resource_seconds(r,'ways')
                reports=read(folder/'reports.json')
                high=[x['p99_ms'] for x in reports if r['roi_seconds']+60<=x['observed_seconds']<min(r['LC_exit_seconds'],r['roi_seconds']+180)]
                row['high_phase_qos_violation_fraction']=sum(x>10 for x in high)/len(high) if high else None
            policy=read(folder/'policy_parameters.json')['active_iie']
            with (folder/'frames.jsonl').open(encoding='utf-8') as f:frames=[json.loads(line) for line in f]
            waits=[];censored=0
            for epoch in policy['epochs']:
                finish=epoch['fit_observed'];resumed=None
                for f in frames:
                    candidates=[f.get('half_policy',{}),f.get('joint',{}).get('policy',{})]
                    if finish is not None and f['observed_seconds']>finish and any(p.get('phase')=='active' and p.get('ready') for p in candidates):
                        resumed=f['observed_seconds'];break
                # A later resource action censors an unfinished epoch.
                next_action=next((e['verified_seconds'] for e in policy['epochs'] if e['verified_seconds']>epoch['verified_seconds']),float('inf'))
                if resumed is not None and resumed>=next_action:resumed=None
                delay=resumed-epoch['verified_seconds'] if resumed is not None else None
                if delay is None:censored+=1
                else:waits.append(delay)
                epochs.append(dict(case=case['id'],action_id=epoch['action_id'],fit_samples=len(epoch['fit']),
                    candidate_tau=epoch['candidate_tau'],resume_s=delay,censored=delay is None))
            row.update(median_resume_s=median(waits) if waits else None,censored_epochs=censored,
                       action_count=len(r['actions']),rf_calls=r['RF_calls'])
        rows.append(row)
    paired=[];defaults={(r['profile'],r['seed']):r for r in rows if r['variant']=='default'}
    metrics=['p99_ms','core_seconds','way_seconds','high_phase_qos_violation_fraction','median_resume_s']
    for row in rows:
        if row['variant']=='default':continue
        base=defaults.get((row['profile'],row['seed']))
        pair=dict(variant=row['variant'],profile=row['profile'],seed=row['seed'],
                  status='complete' if base and base['status']==row['status']=='passed' else 'incomplete')
        for metric in metrics:
            pair[metric+'_delta']=row[metric]-base[metric] if pair['status']=='complete' and row[metric] is not None and base[metric] is not None else None
        paired.append(pair)
    out.mkdir(parents=True,exist_ok=False)
    for name,data in [('runs',rows),('paired_differences',paired),('learning_epochs',epochs)]:
        write(out/(name+'.json'),data)
        if data:
            fields=list(dict.fromkeys(k for r in data for k in r))
            with (out/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
                w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(data)
    write(out/'scope.json',dict(all_planned_runs=len(rows),missing=sum(r['status']=='missing' for r in rows),
        note='Development comparison; failed/missing cases retained. Resume is observed active-ready time, not next action. QoS is periodic P99 fraction, not per-request violation rate. No productive BE measured.'))
    print(out)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--runs',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();summarize(a.runs,a.out)
