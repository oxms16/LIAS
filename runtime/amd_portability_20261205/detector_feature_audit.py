"""Training-only offline detector-input audit, no model refit or hardware I/O."""
import csv
import hashlib
import json
import math
from pathlib import Path
import struct
import numpy as np

BASE=Path(__file__).resolve().parent
DATA=BASE/'collector_v2_20261206'
OUT=BASE/'detector_adaptation_20261206'
OUT.mkdir(exist_ok=True)
read=lambda p:json.loads(p.read_text())
events=read(DATA/'profile_event_pool.json')['events']
plan=read(DATA/'profile_plan.json')
corpus=read(DATA/'profile_development_qualification_v2.json');assert corpus['passed']
accepted={r['name']:r for r in corpus['accepted_cases']}
joined=[];source={};label_check=[];aux=[]
load='de_dis_dispatch_token_stalls1.load_queue_token_stall'
store='de_dis_dispatch_token_stalls1.store_queue_token_stall'
for row in plan['cases']:
    if row['phase']!='development' or row['seed']!=6462:continue
    folder=DATA/'runs'/row['name'];result=read(folder/'result.json');reports=read(folder/'reports.json')
    assert accepted[row['name']]['accepted']
    for name in ('spec.json','result.json','reports.json','perf.csv','lats.bin'):
        digest=hashlib.sha256((folder/name).read_bytes()).hexdigest()
        assert digest==accepted[row['name']]['raw_hashes'][name]
        source[(folder/name).relative_to(BASE).as_posix()]=digest
    raw=list(struct.iter_unpack('<QQQ',(folder/'lats.bin').read_bytes()))
    report_rows=[];index=0
    for i,report in enumerate(reports):
        n=report['requests'];lat=[t/1e6 for q,s,t in raw[index:index+n]];assert len(lat)==n
        index+=n
        if i==0:continue
        start=reports[i-1]['observed_seconds'];end=report['observed_seconds']
        if not .8<=end-start<=1.5:continue
        report_rows.append(dict(begin=start,end=end,p99_ms=report['p99_ns']/1e6,latencies_ms=lat))
    frames={}
    for fields in csv.reader((folder/'perf.csv').read_text().splitlines(),delimiter=';'):
        if len(fields)<6 or fields[3] not in events:continue
        end=float(fields[0])
        try:
            value=float(fields[1]);percent=float(fields[5]);assert math.isfinite(value) and value>=0 and percent>=10
            if fields[2]=='msec':value*=1e6
            elif fields[2]=='usec':value*=1e3
        except (ValueError,AssertionError):value=None
        frames.setdefault(end,{})[fields[3]]=value
    samples=[];previous=0.;used=set()
    for end,items in sorted(frames.items()):
        duration=end-previous;begin=previous;previous=end
        if not .8<=duration<=1.5 or set(items)!=set(events) or any(v is None for v in items.values()):continue
        begin+=result['perf_launch_return_seconds'];end+=result['perf_launch_return_seconds']
        if begin<reports[0]['observed_seconds']+1:continue
        options=[(max(0.,min(end,r['end'])-max(begin,r['begin'])),i,r) for i,r in enumerate(report_rows) if i not in used]
        if not options:continue
        overlap,i,target=max(options,key=lambda x:x[0])
        if overlap<.8*min(duration,target['end']-target['begin']):continue
        if abs((begin+end-target['begin']-target['end'])/2)>.25:continue
        used.add(i)
        samples.append(dict(begin=begin,end=end,rates=[items[e]/duration for e in events],
                            p99_ms=target['p99_ms'],latencies_ms=target['latencies_ms']))
    assert len(samples)>=20,row['name']
    joined.append(dict(case=row,frames=samples))
    if row['pressure']=='none':
        windows=[]
        for i in range(len(samples)-4):
            block=samples[i:i+5]
            if any(abs(a['end']-b['begin'])>.1 for a,b in zip(block,block[1:])):continue
            lat=sorted(v for f in block for v in f['latencies_ms'])
            p99=lat[math.ceil(.99*len(lat))-1]
            windows.append(p99)
        label_check.append(dict(name=row['name'],cores=row['cores'],ways=row['ways'],qps=row['qps'],
                                aligned_frames=len(samples),five_second_windows=len(windows),
                                violating_windows_10ms=sum(v>10 for v in windows),
                                min_window_p99_ms=min(windows),max_window_p99_ms=max(windows)))
    indices=[events.index(load),events.index(store),events.index('instructions')]
    active=[f for f in samples if 11<=f['begin'] and f['end']<=20.5]
    ratios=np.asarray([[f['rates'][i]/f['rates'][indices[2]] for i in indices[:2]] for f in active])
    aux.append(dict(case=row,frames=len(active),load_stall_per_instruction_median=float(np.median(ratios[:,0])),
                    store_stall_per_instruction_median=float(np.median(ratios[:,1]))))

# EIE: fixed initial resources and one fixed request level, following original
# correlation then stable-baseline SD procedure after Z-score standardization.
external=[r for r in joined if r['case']['cores']==2 and r['case']['qps']==600]
X=np.asarray([f['rates'] for r in external for f in r['frames']]);Q=np.asarray([f['p99_ms'] for r in external for f in r['frames']])
sd=X.std(axis=0);valid=np.flatnonzero(sd>0);Z=(X[:,valid]-X[:,valid].mean(axis=0))/sd[valid]
normal=np.asarray([f['rates'] for r in external if r['case']['pressure']=='none' for f in r['frames']])
normal_z=(normal[:,valid]-X[:,valid].mean(axis=0))/sd[valid]
ranking=[]
for j,col in enumerate(valid):
    corr=float(np.corrcoef(Z[:,j],Q)[0,1])
    ranking.append(dict(event=events[col],abs_pearson=abs(corr),pearson=corr,
                        normal_standardized_sd=float(normal_z[:,j].std()),normal_raw_sd=float(normal[:,col].std())))
ranking.sort(key=lambda r:(-r['abs_pearson'],r['event']))
candidates=ranking[:20]
provisional=sorted(candidates,key=lambda r:(r['normal_standardized_sd'],-r['abs_pearson'],r['event']))[:10]
report=dict(training_seed_only=6462,RF_validation_6472_used=False,RF_model_changed=False,
            period_alignment='one-to-one PC/report intervals, >=80% overlap, <=0.25s centre offset, full intervals only',
            EIE=dict(status='PROVISIONAL_NOT_DEPLOYED',selection='Z-score over fixed2core8way600QPS training external cohort; top20 absolute Pearson; retain10 lowest standardized baseline SD',
                     policy='Native25 pool operationalization of paper stages; counts20/10 fixed for this draft, no parameter search or alarm-based optimization',
                     candidates=ranking,provisional_features=[r['event'] for r in provisional]),
            IIE=dict(status='NEEDS_INTERNAL_LOAD_CHARACTERIZATION',safe_or_violation_window_audit=label_check,
                     required='MI vs latency AND window-classifier PC importance intersection, then 1-|corr| clustering; not RF-stress importance top10'),
            auxiliary_A=dict(status='SEMANTIC_CANDIDATE_NOT_DEPLOYED',features=[load,store],training_ratio_summaries=aux,
                 reason='Distinct native load-queue and store-queue dispatch-stall cycles; per-instruction representation to inspect load scaling; no Intel event-equivalence or optimality claim'),
            sources=source,no_detector_alarm_or_tau_claim=True)
(OUT/'training_feature_audit.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(dict(EIE_provisional_features=report['EIE']['provisional_features'],
                     IIE_label_windows=label_check,RF_model_changed=False),indent=2))
