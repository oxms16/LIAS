"""Retrospective audit. Injection labels are not independent saturation ground truth."""
import csv,json,statistics,tarfile
from collections import Counter,defaultdict
from pathlib import Path
HERE=Path(__file__).resolve().parent
SOURCE=HERE.parent/'figures/bic90_fig13_style'
data={}
for archive in ['source_reports.tar.gz','source_supplement36.tar.gz']:
 with tarfile.open(SOURCE/archive) as tf:
  for m in tf.getmembers():
   if m.isfile() and Path(m.name).name in ['summary.json','driver_events.json','reports.json']:
    data.setdefault(Path(m.name).parent.name,{})[Path(m.name).stem]=json.load(tf.extractfile(m))
traces={r['case']:r for r in json.loads((HERE/'all_detector_traces.json').read_text())['runs']}
assert len(traces)==len(data)==126
def write(name,rows):
 with (HERE/name).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
events=[];actions=[];rfrows=[];metadata=[];action_checks=[]
for case,d in sorted(data.items()):
 s=d['summary']; c=s['case'];t0=s['roi_seconds'];ev={v['role']:v['observed_seconds']-t0 for v in d['driver_events']}
 rows=traces[case]['rows'];mixed=c['traffic'] and c['external']!='none'
 metadata.append(dict(case=case,application=c['application'],mode=c['mode'],traffic=c['traffic'],external=c['external'],mixed=mixed,actions=len(s['actions']),max_cores=max([3]+[a['to_cores'] for a in s['actions']]),max_ways=max([8]+[a['to_ways'] for a in s['actions']])))
 for role,start in ev.items():
  if role not in ['traffic_up','external_on']:continue
  for channel in ['eie','aux','external_union','iie']:
   hits=[];last=False
   for r in rows:
    valid=r['valid'] and r['full'] and not r['suppressed']
    if channel=='iie':
     active=valid and r['iie_ready'] and r['iie_alarm'];new=active and not last;last=active
    elif channel=='external_union':new=valid and (r['eie_new'] or r['aux_new'])
    else:new=valid and r[channel+'_new']
    if new and start<=r['time_s']<=start+15:hits.append(r['time_s'])
   latency=[r['observed_seconds']-t0 for r in d['reports'] if start<=r['observed_seconds']-t0<=start+15 and r['p99_ms']>10]
   delay=min(hits)-start if hits else None
   events.append(dict(case=case,application=c['application'],mode=c['mode'],mixed=mixed,external=c['external'],event=role,channel=channel,detected_15s=bool(hits),delay_s=delay,first_violation_delay_s=min(latency)-start if latency else None,lead_to_first_post_event_violation_s=min(latency)-min(hits) if latency and hits else None))
 for a in s['actions']:
  at=a['trigger_observed_seconds']-t0
  stress=ev.get('external_on',1e99)<=at<ev.get('external_off',-1)
  high=ev.get('traffic_up',1e99)<=at<ev.get('traffic_down',-1)
  rf=a.get('RF')
  if mixed and isinstance(rf,dict) and not a['iie_branch']:
   b=rf['sample_begin_seconds']-t0;e=rf['sample_end_seconds']-t0
   if ev.get('external_on',1e99)<=b and e<=ev.get('external_off',-1):
    expected_cpu=c['external']=='cpu'
    compatible=(a['to_cores']>a['from_cores']) if expected_cpu else (a['to_ways']>a['from_ways'])
    action_checks.append(dict(case=case,mode=c['mode'],external=c['external'],reason=a['reason'],RF_prediction=rf['prediction'],cpu_delta=a['to_cores']-a['from_cores'],llc_delta=a['to_ways']-a['from_ways'],compatible_resource_type=compatible))
  actions.append(dict(case=case,mode=c['mode'],mixed=mixed,external=c['external'],time_s=at,high_qps=high,stress_active=stress,reason=a['reason'],eie_branch=a['eie_branch'],iie_branch=a['iie_branch'],cpu_delta=a['to_cores']-a['from_cores'],llc_delta=a['to_ways']-a['from_ways'],verified=a['verified'],rf_prediction=a['RF']['prediction'] if isinstance(a.get('RF'),dict) else None))
 for r in s['RF_predictions']:
  b=r['sample_begin_seconds']-t0;e=r['sample_end_seconds']-t0
  on=ev.get('external_on',1e99);off=ev.get('external_off',1e99)
  boundary=b<on<e or b<off<e
  active=on<=b and e<=off
  label={'cpu':1,'cache':2,'memory':3}[c['external']] if active else 0
  rfrows.append(dict(case=case,mode=c['mode'],mixed=mixed,external=c['external'],boundary=boundary,actual=label,predicted=r['prediction'],correct=label==r['prediction']))
write('event_onset_audit.csv',events);write('actions.csv',actions);write('rf_calls.csv',rfrows);write('run_inventory.csv',metadata)
aggregate=[]
for scope in ['mixed','all']:
 for mode in ['B','I','C']:
  for event,channel in [('traffic_up','iie'),('external_on','eie'),('external_on','aux'),('external_on','external_union')]:
   rs=[r for r in events if r['mode']==mode and r['event']==event and r['channel']==channel and (scope=='all' or r['mixed'])]
   delays=[r['delay_s'] for r in rs if r['detected_15s']]; leads=[r['lead_to_first_post_event_violation_s'] for r in rs if r['lead_to_first_post_event_violation_s'] is not None]
   aggregate.append(dict(scope=scope,mode=mode,event=event,channel=channel,events=len(rs),detected=len(delays),onset_detection_pct=100*len(delays)/len(rs) if rs else None,median_delay_s=statistics.median(delays) if delays else None,violation_and_detection_pairs=len(leads),median_lead_s=statistics.median(leads) if leads else None))
write('onset_summary.csv',aggregate)
write('rf_only_action_type_check.csv',action_checks)
print('MIXED ONSET AUDIT, 15 second window, recorded detectors (not necessarily enabled control branch)')
for r in aggregate:
 if r['scope']=='mixed':print(r)
print('MIXED ACTIONS')
for mode in ['B','I','C']:
 aa=[a for a in actions if a['mode']==mode and a['mixed']];rr=[r for r in rfrows if r['mode']==mode and r['mixed'] and not r['boundary']]
 print(mode,dict(actions=len(aa),verified=sum(a['verified'] for a in aa),reasons=dict(Counter(a['reason'] for a in aa)),RF_nonboundary=len(rr),RF_wrong=sum(not r['correct'] for r in rr),RF_active=sum(r['actual']!=0 for r in rr),RF_active_wrong=sum(r['actual']!=0 and not r['correct'] for r in rr)))
for mode in ['B','C']:
 aa=[a for a in action_checks if a['mode']==mode]
 print('RF-only action type mismatch against injected stress',mode,sum(not a['compatible_resource_type'] for a in aa),len(aa))
# Source is the six matrices in Figure 12 of the supplied current PDF.
matrices={'Xapian':[[105,0,0,0],[0,99,0,0],[0,4,95,0],[0,0,0,99]],'Img-dnn':[[100,0,0,0],[0,24,0,0],[1,0,23,0],[0,0,0,24]],'Specjbb':[[88,0,2,0],[0,90,0,0],[19,0,70,1],[0,0,0,90]],'Masstree':[[90,0,0,0],[0,90,0,0],[4,0,86,0],[0,0,0,90]],'Moses':[[228,1,1,0],[3,27,0,0],[2,0,28,0],[0,0,0,30]],'Login':[[68,0,22,0],[0,90,0,0],[40,0,50,0],[0,0,0,90]]}
metrics=[]
for app,m in matrices.items():
 n=sum(map(sum,m))
 for j,label in enumerate(['No','CPU','Cache','Memory']):
  tp=m[j][j];fp=sum(row[j] for i,row in enumerate(m) if i!=j);fn=sum(m[j])-tp;tn=n-tp-fp-fn
  metrics.append(dict(application=app,label=label,n=n,TP=tp,FP=fp,FN=fn,TN=tn,precision=tp/(tp+fp) if tp+fp else 0,recall=tp/(tp+fn),F1=2*tp/(2*tp+fp+fn),FPR=fp/(fp+tn)))
write('figure12_sample_classification_metrics.csv',metrics)
print('OUTPUT',HERE)
