"""Read-only all-case raw checks, absolute outcomes and labelled development plots."""
import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
import numpy as np
from common import save,sha


def analyze(root):
    p=json.loads((root/'protocol.json').read_text());results=[]
    for case in p['cases']:
        d=root/case['id'];r=json.loads((d/'summary.json').read_text())
        raw=np.fromfile(d/'captured/lats.bin',dtype=np.uint64)
        fresh=sha(d/'captured/lats.bin')!=sha(d/'original_app_files/lats.bin')
        if r['status']=='passed':
            assert fresh and raw.size%3==0 and raw.size//3==r['requests']
            assert sha(d/'captured/lats.bin')==r['latency_sha256']
            assert np.isclose(np.percentile(raw.reshape(-1,3)[:,2],99)/1e6,r['pooled_p99_ms'],rtol=1e-12,atol=1e-12)
        row={'case':case['id'],'mode':case['mode'],'seed':case['seed'],'status':r['status'],'requests':r['requests'],
             'P99_ms':r['pooled_p99_ms'],'violation10':r['high_violation_ratio_10ms'],'violation20':r['high_violation_ratio_20ms'],
             'high_reports':r['high_report_count'],'RF_calls':r['RF_calls'],'RF_gap_seconds':r['RF_gaps_seconds'],
             'actions':len(r['actions']),'active_monitor_coverage':r['active_monitor_coverage'],
             'whole_ROI_observed_fraction':r['whole_ROI_valid_observed_seconds']/r['whole_ROI_seconds'] if r['whole_ROI_seconds'] else None}
        if r['BE_final_state']:
            s=r['BE_final_state'];row['BE_task_seconds']=(datetime.fromisoformat(s['FinishedAt'].replace('Z','+00:00'))-datetime.fromisoformat(s['StartedAt'].replace('Z','+00:00'))).total_seconds()
        else:row['BE_task_seconds']=None
        state=[3,8];last=r['roi_seconds'];core_seconds=way_seconds=0.
        for a in r['actions']:
            edge=a['verified_seconds']
            if last is not None:
                core_seconds+=max(0.,edge-last)*state[0];way_seconds+=max(0.,edge-last)*state[1]
            state=[a['to_cores'],a['to_ways']];last=edge
        if last is not None and r['LC_exit_seconds'] is not None:
            core_seconds+=max(0.,r['LC_exit_seconds']-last)*state[0];way_seconds+=max(0.,r['LC_exit_seconds']-last)*state[1]
        row['LC_allocated_core_seconds']=core_seconds;row['LC_allocated_way_seconds']=way_seconds
        results.append(row)
    with (root/'per_run.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    summary={'planned':len(p['cases']),'available':len(results),'passed':sum(r['status']=='passed' for r in results),
             'phase':p['phase'],'scope':p['role'],'per_run':results,'groups':{}}
    for mode in sorted({r['mode'] for r in results}):
        rows=[r for r in results if r['mode']==mode and r['status']=='passed'];group={'passed_n':len(rows)}
        for key in ['P99_ms','violation10','violation20','BE_task_seconds','LC_allocated_core_seconds','RF_gap_seconds']:
            vals=[r[key] for r in rows if r.get(key) is not None]
            group[key]={'median':float(np.median(vals)),'min':min(vals),'max':max(vals)} if vals else None
        summary['groups'][mode]=group
    save(root/'analysis_summary.json',summary)
    if p['phase'] in ['preflight','evaluation']:
        for case in p['cases']:
            if p['phase']=='evaluation' and case['seed']!=p['evaluation_seeds'][0]:continue
            if json.loads((root/case['id']/'summary.json').read_text())['status']=='passed':plot(root/case['id'],p)
    print(json.dumps({'planned':len(p['cases']),'passed':summary['passed'],'per_run':str(root/'per_run.csv')}),flush=True)


def plot(d,p):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    r=json.loads((d/'summary.json').read_text());roi=r['roi_seconds']
    frames=[json.loads(x) for x in (d/'frames.jsonl').read_text().splitlines()]
    rows=[f for f in frames if f.get('signals',{}).get('state')=='observed']
    reports=json.loads((d/'reports.json').read_text())
    fig,ax=plt.subplots(4,1,figsize=(10,10),sharex=True)
    t=[f['end_seconds']-roi for f in rows]
    ax[0].plot(t,[f['signals']['eie'] for f in rows],label='abs EIE')
    ax[0].plot(t,[p['fixed_T'] if r['case']['mode']=='A' else f['signals']['ucl'] for f in rows],label='T / raw-window UCL')
    ax[0].set_ylabel('EIE');ax[0].legend(loc='upper left')
    ax[1].plot(t,[f['signals']['iie'] for f in rows],label='signed IIE')
    if r['tau'] is not None:ax[1].axhline(r['tau'],color='orange',ls='--',label='tau')
    ax[1].set_ylabel('IIE');ax[1].legend(loc='upper left')
    ax[2].plot([x['observed_seconds']-roi for x in reports],[x['p99_ms'] for x in reports],label='periodic P99')
    ax[2].axhline(10,color='red',ls='--',label='10ms dev reference');ax[2].set_yscale('log');ax[2].set_ylabel('P99 (ms)');ax[2].legend()
    edges=[0.]+[a['verified_seconds']-roi for a in r['actions']]+[r['LC_exit_seconds']-roi]
    cores=[3]+[a['to_cores'] for a in r['actions']];ways=[8]+[a['to_ways'] for a in r['actions']]
    ax[3].stairs(cores,edges,label='LC cores');ax[3].stairs(ways,edges,label='LC ways');ax[3].set_ylabel('Allocated');ax[3].legend()
    for a in ax:
        for g in json.loads((d/'RF_gaps.json').read_text()):a.axvspan(g['start_seconds']-roi,g['end_seconds']-roi,color='gray',alpha=.25)
        for e in json.loads((d/'driver_events.json').read_text()):a.axvline(e['observed_seconds']-roi,color='purple' if e['kind']=='BE' else 'green',ls=':')
        a.grid(alpha=.2)
    ax[-1].set_xlabel('Seconds from first observed ROI report; gray = RF monitoring gaps')
    fig.suptitle(d.name+' | actual counter-triggered bounded development controller')
    fig.tight_layout();fig.savefig(d/'timeline.png',dpi=150);plt.close(fig)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();analyze(a.root.resolve())
