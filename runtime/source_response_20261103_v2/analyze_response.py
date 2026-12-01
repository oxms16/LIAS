"""All-run diagnostics; injected source labels are never model inputs."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt


def read(path): return json.loads(path.read_text())
def lines(path): return [json.loads(v) for v in path.read_text().splitlines() if v.strip()]
def stats(v): return {'median':float(np.median(v)),'min':float(min(v)),'max':float(max(v))} if v else None
def write_csv(path, rows):
    if not rows: return
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def truth(frame,r,p,launch):
    t=frame['end_seconds']; begin=t-frame['interval_seconds']; guard=p['phase_guard_seconds']
    q=r['high_write_seconds'] if r['case']['high_qps']>p['low_qps'] else None
    e=r['external_ready_seconds']; bounds=[]
    if q is not None: bounds.append((q-guard,q+guard))
    if e is not None: bounds.append((launch['start_request_seconds']-guard,e+guard))
    if any(begin<hi and t>lo for lo,hi in bounds): return None
    q_active=q is not None and begin>=q+guard
    e_active=e is not None and begin>=e+guard
    return 'both' if q_active and e_active else 'qps_only' if q_active else 'external_only' if e_active else 'neither'


def analyze(root, output=None):
    destination=output if output is not None else root
    if output is not None: destination.mkdir(parents=True,exist_ok=False)
    p=read(root/'protocol.json'); rows=[]; phases=[]; delays=[]; all_cases=[]; errors=[]
    provenance=read(root/'provenance.json') if (root/'provenance.json').exists() else {}
    for c in p['cases']:
        folder=root/c['id']
        if not (folder/'summary.json').exists():
            errors.append(c['id']+':missing summary');continue
        r=read(folder/'summary.json'); reports=[v for v in lines(folder/'reports.jsonl') if 'p99_ms' in v]
        frames=[v for v in lines(folder/'frames.jsonl') if v.get('signals',{}).get('state')=='observed']
        raw=folder/'captured/lats.bin'; identity=raw.exists() and hashlib.sha256(raw.read_bytes()).hexdigest()==r['latency_sha256']
        raw_values=np.fromfile(raw,dtype=np.uint64).reshape(-1,3) if identity else np.zeros((0,3))
        identity=identity and len(raw_values)==r['recorded_requests'] and bool(np.isclose(np.percentile(raw_values[:,2]/1e6,99),r['pooled_p99_ms'])) if len(raw_values) else False
        if not identity or r['status']!='passed': errors.append(c['id']+':quality or raw identity')
        launch=read(folder/'stress_launch.json') if (folder/'stress_launch.json').exists() else {}
        row={'id':c['id'],'acquisition_segment':provenance.get('cases',{}).get(c['id'],{}).get('segment','single'),
             'seed':c['seed'],'qps':c['high_qps'],'external':c['external'],'offset':c['external_offset_seconds'],
             'status':r['status'],'raw_identity':identity,'actual':r['recorded_requests'],'count_delta':r['recorded_requests']-r['expected_requests'],
             'pooled_p99_ms':r['pooled_p99_ms'],'queue_p99_ms':r['pooled_queue_p99_ms'],'service_p99_ms':r['pooled_service_p99_ms'],
             'high_violation10':r['high_violation_ratio_10ms'],'high_violation20':r['high_violation_ratio_20ms'],
             'counter_coverage':r['counter_time_coverage'],'floored_features':'|'.join(r['floored_features'])}
        rows.append(row)
        stable=[f for f in frames if f['valid'] and f['end_seconds']<=r['exit_seconds']-.5 and f['signals']['eie']['signed']['ready']]
        for label in ['neither','qps_only','external_only','both']:
            fs=[f for f in stable if truth(f,r,p,launch)==label]
            if not fs: continue
            phases.append({'id':c['id'],'seed':c['seed'],'qps':c['high_qps'],'external':c['external'],'phase':label,'frames':len(fs),
                           'signed_eie_alarm_fraction':sum(f['signals']['eie']['signed']['alarm'] for f in fs)/len(fs),
                           'absolute_eie_alarm_fraction':sum(f['signals']['eie']['absolute']['alarm'] for f in fs)/len(fs),
                           'iie_alarm_fraction':sum(f['signals']['iie_alarm'] for f in fs)/len(fs),
                           'iie_median':float(np.median([f['signals']['iie'] for f in fs])),
                           'signed_eie_median':float(np.median([f['signals']['eie']['signed']['value'] for f in fs]))})
        for event,onset in [('qps_increase',r['high_write_seconds'] if c['high_qps']>p['low_qps'] else None),('external_worker',r['external_ready_seconds'])]:
            if onset is None: continue
            for metric in ['signed','absolute','iie']:
                def alarm(f,new=False):
                    sig=f['signals']
                    return sig['iie_new_alarm' if new else 'iie_alarm'] if metric=='iie' else sig['eie'][metric]['new_alarm' if new else 'alarm']
                before=[f for f in stable if f['observed_seconds']<onset]
                after=[f for f in stable if f['observed_seconds']>=onset and alarm(f,True)]
                delays.append({'id':c['id'],'event':event,'metric':metric,'preexisting_alarm':bool(before and alarm(before[-1])),
                               'first_new_edge_delay_seconds':after[0]['observed_seconds']-onset if after else None,
                               'scope':'Observed driver/worker marker to new edge; not causal attribution or QoS prediction'})
        all_cases.append((c,r,reports,frames))
    write_csv(destination/'per_run.csv',rows);write_csv(destination/'per_phase.csv',phases);write_csv(destination/'event_edges.csv',delays)
    groups=[]
    for q in sorted({c['high_qps'] for c in p['cases']}):
        for ext in p['stressors']:
            selected=[r for r in rows if r['qps']==q and r['external']==ext]
            if not selected: continue
            valid=[r for r in selected if r['status']=='passed' and r['raw_identity']]
            groups.append({'qps':q,'external':ext,'runs':len(selected),'valid':len(valid),
                           **{key:stats([r[key] for r in valid]) for key in ['pooled_p99_ms','high_violation10','high_violation20']}})
    result={'planned':len(p['cases']),'available':len(rows),'valid':sum(r['status']=='passed' and r['raw_identity'] for r in rows),
            'errors':errors,'tau':p['tau'],'groups':groups,
            'source_root':str(root.resolve()),'analyzer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'acquisition_provenance':provenance,
            'scope':'Fixed-resource fixed-low-baseline development diagnosis. Primary signed EIE; historical absolute EIE separately retained. No resource actions, source-classifier accuracy, BEthroughput or complete source-separation claim.'}
    (destination/'analysis_summary.json').write_text(json.dumps(result,indent=2)+'\n')
    # Predeclared first seed for evaluation, every short check for preflight.
    seed=p['evaluation_seeds'][0] if p['phase']=='evaluation' else None
    for ext in p['stressors']:
        selected=[v for v in all_cases if v[0]['external']==ext and (seed is None or v[0]['seed']==seed)]
        if not selected: continue
        selected.sort(key=lambda v:v[0]['high_qps'])
        fig,axes=plt.subplots(3,len(selected),figsize=(6*len(selected),8),squeeze=False,sharex='col',constrained_layout=True)
        for col,(c,r,reports,frames) in enumerate(selected):
            roi=r['roi_seconds']; x=[f['end_seconds']-roi for f in frames]
            axes[0,col].plot([v['observed_seconds']-roi for v in reports],[v['p99_ms'] for v in reports],color='#0072B2')
            axes[0,col].axhline(10,color='black',linestyle='--',linewidth=.8);axes[0,col].set_yscale('log')
            axes[1,col].plot(x,[f['signals']['eie']['signed']['value'] for f in frames],label='Signed EIE')
            axes[1,col].plot(x,[f['signals']['eie']['signed']['ucl'] if f['signals']['eie']['signed']['ready'] else np.nan for f in frames],linestyle='--',label='Current-inclusive UCL')
            axes[2,col].plot(x,[f['signals']['iie'] for f in frames],label='Signed IIE')
            if p['tau'] is not None: axes[2,col].axhline(p['tau'],color='#D55E00',linestyle='--',label='Frozen tau')
            for ax in axes[:,col]:
                if c['high_qps']>p['low_qps'] and r['high_write_seconds'] is not None:
                    ax.axvline(r['high_write_seconds']-roi,color='black',linestyle='--',alpha=.5)
                if r['external_ready_seconds'] is not None:
                    ax.axvline(r['external_ready_seconds']-roi,color='#D55E00',linestyle=':',alpha=.8)
                ax.grid(alpha=.2)
            axes[0,col].set_title(f"QPS {p['low_qps']} to {c['high_qps']} | injection: {ext}")
            axes[0,col].set_ylabel('Periodic P99 (ms, log)');axes[1,col].set_ylabel('EIE / UCL');axes[2,col].set_ylabel('IIE')
            axes[1,col].legend(fontsize=8);axes[2,col].legend(fontsize=8);axes[2,col].set_xlabel('Seconds since observed ROI')
        fig.suptitle(f'Fixed 3 cores / 8 shared LLC ways\nSeed {seed if seed is not None else "short checks"}; black: QPS write; orange: worker observed',fontsize=9)
        fig.savefig(destination/f'trace_{ext}.png',dpi=160);fig.savefig(destination/f'trace_{ext}.pdf');plt.close(fig)
    print(json.dumps({k:result[k] for k in ['planned','available','valid','errors','tau']}),flush=True)
    if errors or len(rows)!=len(p['cases']): raise RuntimeError('Incomplete or invalid acquisition; all available results retained')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);parser.add_argument('--out',type=Path)
    args=parser.parse_args();analyze(args.root,args.out)
