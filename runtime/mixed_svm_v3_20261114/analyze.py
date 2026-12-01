"""Fixed source-event and diagnostic joint-output scores; never control inputs."""
import argparse
import csv
import json
from pathlib import Path
import numpy as np
from design import read,save
from event_metrics import event_metrics,match_events,negative_windows


def table(path,rows):
    if not rows:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def lines(p):return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()]


def analyze(root,out):
    assert read(root/'read_only_audit.json')['passed'];out.mkdir(exist_ok=False)
    cfg=read(root/'protocol.json');runs=[];events=[];scores=[];negative=[];observations=[];joint=[];class_events=[]
    for case in cfg['cases']:
        d=root/case['id'];r=read(d/'summary.json');frames=lines(d/'frames.jsonl');driver=read(d/'driver_events.json')
        preds=read(d/'predictions.json');main={f['stream_frame_id']:f for f in frames};scored=[]
        meta={k:case[k] for k in ['id','group','external','traffic','seed']}
        for f in frames:
            if 'source_detectors' not in f:continue
            s=f['shadow'];permission=s['would_request_classifier'];ready=bool(f['signals'].get('ucl_ready')) and f['valid']
            gate_ready=ready and (s['iie_state'] is not None or f['source_detectors']['stall2_per_instruction'].get('alarm',False))
            shadow=dict(ready=gate_ready,above=permission,alarm=permission,new_alarm=s['new_request_edge'])
            scored.append({**f,'source_detectors':{**f['source_detectors'],'IIE':f['iie_observer'],'shadow_permission':shadow}})
        for channel,target in [('original10','external_on'),('stall2_per_instruction','external_on'),('IIE','traffic_up'),('shadow_permission','external_on')]:
            truths=[]
            for e in driver:
                if e['role'] not in ['traffic_up','traffic_down','external_on','external_off']:continue
                at=r['pressure_ready_seconds'] if e['kind']=='pressure' else r['pressure_stop_seconds'] if e['kind']=='pressure_stop' else e['observed_seconds']
                if e['role']==target:truths.append(at)
                for horizon in [15,30]:events.append({**meta,**event_metrics(scored,channel,e['role'],at,horizon,r['LC_exit_seconds'])})
            edges=[f['observed_seconds'] for f in scored if f['source_detectors'][channel].get('new_alarm') and r['roi_seconds']<=f['observed_seconds']<=r['roi_seconds']+case['nominal_roi_seconds']]
            metrics=[event_metrics(scored,channel,target,t,15,r['LC_exit_seconds']) for t in truths]
            known=[m['event_seconds'] for m in metrics if m['status']=='observed'];unknown=[t for t in truths if t not in known]
            predictions=[t for t in edges if not any(x<=t<=x+15 for x in unknown)]
            allowed=[(m['event_seconds'],m['event_seconds']+m['fresh_delay_seconds']) for m in metrics if m['status']=='observed' and m['fresh_delay_seconds'] is not None]
            actual=match_events(predictions,known);strict=match_events(predictions,known,eligible_pairs=allowed)
            nf=[{**f,'channel':f['source_detectors'][channel]} for f in scored]
            windows=negative_windows(nf,edges,truths,r['roi_seconds'],r['LC_exit_seconds'],case['nominal_roi_seconds'])
            nw=[w for w in windows if w['known']]
            scores.append(dict(**meta,channel=channel,target=target,actual_TP=actual['TP'],actual_FP=actual['FP'],actual_FN=actual['FN'],
                strict_TP=strict['TP'],strict_FP=strict['FP'],strict_FN=strict['FN'],unknown_positive_events=len(unknown),
                valid_negative_windows=len(nw),false_alarm_windows=sum(w['new_alarm'] for w in nw),unknown_negative_windows=len(windows)-len(nw),
                actual_delays=[x['delay_seconds'] for x in actual['matches']]))
            negative.extend({**meta,**w,'channel':channel} for w in windows)
        if case['external']!='none':
            at=r['pressure_ready_seconds'];label={'cpu':1,'cache':2,'memory':3}[case['external']]
            prior=[p for p in preds if p['observed_seconds']<at]
            for horizon in [15,30]:
                selected=[p for p in preds if p['begin_seconds']>=at and p['end_seconds']<=at+horizon]
                coverage=sum(p['end_seconds']-p['begin_seconds'] for p in selected)/horizon
                first=next((p['observed_seconds']-at for p in selected if p['prediction']==label and p['observed_seconds']<=at+horizon),None)
                class_events.append(dict(**meta,horizon_seconds=horizon,valid_time_coverage=min(1.,coverage),known=coverage>=.8 and r['LC_exit_seconds']>=at+horizon,
                    first_correct_delay_seconds=first,type_carryin=bool(prior and prior[-1]['prediction']==label),
                    scope='Continuous diagnostic classifier only, not fresh alarm-driven latency.'))
        for p in preds:
            f=main[p['frame_id']];state=f.get('shadow',{}).get('iie_state');permission=f.get('shadow',{}).get('would_request_classifier',False)
            row=dict(**meta,frame_id=p['frame_id'],begin_seconds=p['begin_seconds'],end_seconds=p['end_seconds'],
                scored=p['scored'],context=p['context'],traffic_label=p['traffic_label'],external_label=p['external_label'],
                iie_state=state,svm_prediction=p['prediction'],shadow_permission=permission,actual_alarm_call=None)
            observations.append(row)
        selected=[p for p in observations if p['id']==case['id'] and p['scored']]
        cm=np.zeros((4,4),dtype=int)
        for p in selected:cm[p['external_label'],p['svm_prediction']]+=1
        mixed=[p for p in selected if p['traffic_label']==1 and p['external_label']!=0]
        known=[p for p in mixed if p['iie_state'] is not None]
        correct=[p for p in known if p['iie_state'] is True and p['svm_prediction']==p['external_label']]
        joint.append(dict(**meta,mixed_samples=len(mixed),known_joint_samples=len(known),unknown_joint_samples=len(mixed)-len(known),
            both_correct_in_diagnostics=len(correct),both_correct_fraction_of_known=len(correct)/len(known) if known else None,
            correct_external_but_shadow_blocked=sum(p['svm_prediction']==p['external_label'] and not p['shadow_permission'] for p in mixed),
            scope='Diagnostic source outputs plus shadow permission; no actual scheduling claims.'))
        runs.append(dict(**meta,requests=r['requests'],SVM_samples=r['RF_samples'],selected_samples=len(selected),confusion=cm.tolist(),
            selected_accuracy=float(cm.trace()/cm.sum()) if cm.sum() else None,P99_ms=r['pooled_p99_ms'],actual_alarm_calls=0,actions=0))
    groups=[]
    for group,external in sorted({(r['group'],r['external']) for r in runs}):
        rs=[r for r in runs if (r['group'],r['external'])==(group,external)];cm=np.sum([np.asarray(r['confusion']) for r in rs],axis=0)
        tp=cm.diagonal();actual=cm.sum(axis=1);assigned=cm.sum(axis=0)
        groups.append(dict(group=group,external=external,runs=len(rs),samples=int(cm.sum()),accuracy=float(cm.trace()/cm.sum()) if cm.sum() else None,confusion=cm.tolist(),
            precision=np.divide(tp,assigned,out=np.zeros(4),where=assigned>0).tolist(),recall=np.divide(tp,actual,out=np.zeros(4),where=actual>0).tolist(),
            F1=np.divide(2*tp,actual+assigned,out=np.zeros(4),where=(actual+assigned)>0).tolist()))
    for name,rows in [('events.csv',events),('cause_scores.csv',scores),('negative_windows.csv',negative),('diagnostic_observations.csv',observations),('joint_output.csv',joint),('classifier_event_windows.csv',class_events)]:table(out/name,rows)
    save(out/'summary.json',dict(runs=runs,groups=groups,joint=joint,event_scores=scores,actual_alarm_calls=0,actions=0,
        scope='Fixed resources, frozen formulas and SVM; diagnostics and shadow permissions separate. No new training, threshold optimization or actual mitigation benefit.'))
    print(json.dumps(dict(analyzed_runs=len(runs),diagnostic_samples=len(observations),actual_alarm_calls=0,actions=0)))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args();analyze(a.root.resolve(),a.out.resolve())
