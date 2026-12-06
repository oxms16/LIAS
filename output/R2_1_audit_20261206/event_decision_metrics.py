"""Retrospective matched 15-s event/control-window scoring of recorded control outputs."""
import csv,json,statistics,tarfile
from pathlib import Path
P=Path(__file__).resolve().parent
S=P.parent/'figures/bic90_fig13_style'
sources={}
for arc in ['source_reports.tar.gz','source_supplement36.tar.gz']:
 with tarfile.open(S/arc) as t:
  for m in t.getmembers():
   if m.isfile() and Path(m.name).name in ['summary.json','driver_events.json','reports.json']:
    sources.setdefault(Path(m.name).parent.name,{})[Path(m.name).stem]=json.load(t.extractfile(m))
traces=json.loads((P/'all_detector_traces.json').read_text())['runs']
details=[]
for trace in traces:
 d=sources[trace['case']];s=d['summary'];c=s['case'];t0=s['roi_seconds']
 if not(c['traffic'] and c['external']!='none'):continue
 ev={e['role']:e['observed_seconds']-t0 for e in d['driver_events']}
 for cause,field,pos,neg in [('QPS-rise','iie_requested',ev['traffic_up'],ev['traffic_up']-15),('external-on','rf_requested',ev['external_on'],ev['traffic_up'])]:
  hits=[];last=False
  for r in trace['rows']:
   active=r['valid'] and r['full'] and not r['suppressed'] and r[field]
   if active and not last:hits.append(r['time_s'])
   last=active
  for label,start in [(1,pos),(0,neg)]:
   h=[t for t in hits if start<=t<start+15]
   violations=[r['observed_seconds']-t0 for r in d['reports'] if start<=r['observed_seconds']-t0<start+15 and r['p99_ms']>10]
   details.append(dict(case=trace['case'],application=c['application'],mode=c['mode'],cause=cause,label=label,start_s=start,end_s=start+15,predicted=int(bool(h)),first_detection_s=min(h) if h else None,delay_s=min(h)-start if h and label else None,lead_s=min(violations)-min(h) if label and h and violations else None))
def write(name,rows):
 with (P/name).open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
summary=[]
for mode in ['B','I','C']:
 for cause in ['QPS-rise','external-on']:
  rr=[r for r in details if r['mode']==mode and r['cause']==cause]
  tp=sum(r['label']==1 and r['predicted']==1 for r in rr);fn=sum(r['label']==1 and r['predicted']==0 for r in rr)
  fp=sum(r['label']==0 and r['predicted']==1 for r in rr);tn=sum(r['label']==0 and r['predicted']==0 for r in rr)
  delays=[r['delay_s'] for r in rr if r['delay_s'] is not None]
  leads=[r['lead_s'] for r in rr if r['lead_s'] is not None]
  summary.append(dict(mode=mode,cause=cause,TP=tp,FN=fn,FP=fp,TN=tn,precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn),F1=2*tp/(2*tp+fp+fn),FPR=fp/(fp+tn),median_delay_s=statistics.median(delays) if delays else None,lead_pairs=len(leads),median_lead_s=statistics.median(leads) if leads else None))
write('event_decision_windows.csv',details);write('event_decision_metrics.csv',summary)
for r in summary:print(r)
(P/'event_scoring_protocol.txt').write_text('Retrospective event/control-window audit, not a predeclared experiment protocol. Each of 27 mixed runs per scheme supplies one positive and one matched 15-second negative window for each cause. QPS-rise positives start at actual QPS rise; negatives are the preceding 15 seconds of unchanged low input. External-on positives start at actual external injection; negatives are the first 15 seconds after QPS rise, before any external injection. The prediction is a rising edge of the recorded enabled control output iie_requested or rf_requested in the window, after valid/full/unsuppressed gating. Multiple edges in one window count once. Counts include unavailable/suppressed outputs as no detection; no missed event is dropped. Precision, recall and F1 use TP/FN/FP/TN over these event/control opportunities; FPR denominator is the 27 negative control windows, not monitoring frames or arbitrary all-run time. Results concern new injected cause events and chosen matched controls, not universal saturation ground truth, all-run false-alarm rate, or simultaneous-onset events. B/I/C are the recorded external/internal/joint configurations. No-positive-prediction precision is undefined.\n',encoding='utf-8')
