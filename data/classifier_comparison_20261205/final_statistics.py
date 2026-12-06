"""Final fixed-model analysis. No tuning, exclusions or replacement of frozen models."""
import csv,hashlib,json,platform,sys,warnings
from pathlib import Path
from time import perf_counter
import joblib,numpy as np,sklearn
from sklearn.base import clone
from sklearn.metrics import accuracy_score,classification_report,confusion_matrix,f1_score
from threadpoolctl import threadpool_limits
ROOT=Path(__file__).parent;R=ROOT/'prospective_v1';OUT=ROOT/'final_results'
OUT.mkdir(exist_ok=False)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(name,x):(OUT/name).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
def csvout(name,rows):
 with (OUT/name).open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def metrics(y,p):
 return {'accuracy':float(accuracy_score(y,p)),'macro_f1':float(f1_score(y,p,labels=[0,1,2,3],average='macro',zero_division=0)),
  'weighted_f1':float(f1_score(y,p,average='weighted',zero_division=0))}
d=json.loads((R/'final_snapshot.json').read_text(encoding='utf-8-sig'));assert len(d['runs'])==72 and d['status']['state']=='complete'
manifest=json.loads((R/'models_frozen.json').read_text(encoding='utf-8'));inventory=json.loads((R/'training_inventory.json').read_text(encoding='utf-8'))
apps=['xapian','moses','img-dnn','masstree','specjbb','login'];models=['LR','DT','RF_table','SVM','MLP','KNN','RF_system_refit'];seeds=[1260501,1260503,1260505]
keys={(r['application'],r['seed'],r['ground_truth']) for r in d['runs']};assert len(keys)==72
assert keys=={(a,s,c) for a in apps for s in seeds for c in range(4)}
predictions=[];byrun=[];byseed=[];byapp=[];classes=[];confusions=[];costs=[];overlap=[]
with threadpool_limits(limits=1):
 for app in apps:
  runs=[r for r in d['runs'] if r['application']==app];assert len(runs)==12
  inv=next(r for r in inventory if r['application']==app);data=np.load(inv['dataset'],allow_pickle=False);trainX,trainy=data['X'],data['y']
  assert sha(Path(inv['dataset']))==inv['dataset_sha256']
  tests=np.asarray([s['input'] for r in runs for s in r['samples']],dtype=float)
  exact=len(set(map(tuple,trainX)) & set(map(tuple,tests)))
  overlap.append({'application':app,'train_rows':len(trainy),'train_runs':inv['training_runs'],'test_runs':12,'test_rows':len(tests),'exact_train_test_feature_rows_shared':exact,
   'case_ids_shared':len(set(inv['training_cases']) & {r['case'] for r in runs})})
  for name in models:
   meta=next(m for m in manifest if m['application']==app and m['model']==name);path=R/meta['file'];assert sha(path)==meta['sha256'];model=joblib.load(path)
   rows=[]
   for r in runs:
    assert r['passed'] and r['feature_order']==meta['features'] and len(r['samples'])==30
    X=np.asarray([s['input'] for s in r['samples']],dtype=float);assert np.isfinite(X).all()
    pp=model.predict(X).astype(int);yy=np.full(len(pp),r['ground_truth'])
    byrun.append({'application':app,'model':name,'seed':r['seed'],'case':r['case'],'label':r['ground_truth'],'n':len(pp),**metrics(yy,pp)})
    rows.extend({'application':app,'model':name,'seed':r['seed'],'case':r['case'],'frame':s['stream_frame_id'],'true':int(y),'pred':int(p)} for s,y,p in zip(r['samples'],yy,pp))
   predictions.extend(rows);y=[r['true'] for r in rows];p=[r['pred'] for r in rows]
   report=classification_report(y,p,labels=[0,1,2,3],output_dict=True,zero_division=0)
   confusions.append({'application':app,'model':name,'matrix':confusion_matrix(y,p,labels=[0,1,2,3]).tolist()})
   seedmetrics=[]
   for seed in seeds:
    rr=[r for r in rows if r['seed']==seed];assert len(rr)==120
    g={'application':app,'model':name,'seed':seed,'n':120,**metrics([r['true'] for r in rr],[r['pred'] for r in rr])};byseed.append(g);seedmetrics.append(g)
   v=np.asarray([g['accuracy'] for g in seedmetrics]);fv=np.asarray([g['macro_f1'] for g in seedmetrics])
   byapp.append({'application':app,'model':name,'n':360,'correct':int(sum(a==b for a,b in zip(y,p))),**metrics(y,p),
    'accuracy_seed_sd':float(v.std(ddof=1)),'accuracy_seed_min':float(v.min()),'accuracy_seed_max':float(v.max()),'macro_f1_seed_sd':float(fv.std(ddof=1))})
   for c,label in enumerate(['no','cpu','cache','memory']):classes.append({'application':app,'model':name,'class':label,**report[str(c)]})
   fit=[];warn=[]
   for _ in range(3):
    mm=clone(model)
    with warnings.catch_warnings(record=True) as caught:
     start=perf_counter();mm.fit(trainX,trainy);fit.append((perf_counter()-start)*1000)
    warn.extend(str(w.message) for w in caught)
   # Timings use frozen predictor and include any pipeline scaler.
   model.predict(tests);model.predict(tests[:1]);batch=[];single=[]
   for i in range(30):
    t=perf_counter();model.predict(tests);batch.append((perf_counter()-t)*1e6/len(tests))
    t=perf_counter();model.predict(tests[i:i+1]);single.append((perf_counter()-t)*1e6)
   costs.append({'application':app,'model':name,'train_rows':len(trainy),'fit_ms_median':float(np.median(fit)),
    'batch_us_per_sample_median':float(np.median(batch)),'single_predict_us_median':float(np.median(single)),
    'fit_ms':fit,'batch_us_per_sample':batch,'single_predict_us':single,'warnings':warn})
  print(app,'analyzed',flush=True)
overall=[]
for name in models:
 rr=[r for r in byapp if r['model']==name];cc=[r for r in costs if r['model']==name]
 block=[np.mean([r['accuracy'] for r in byseed if r['model']==name and r['seed']==s]) for s in seeds]
 overall.append({'model':name,'accuracy_app_mean':float(np.mean([r['accuracy'] for r in rr])),
  'macro_f1_app_mean':float(np.mean([r['macro_f1'] for r in rr])),'weighted_f1_app_mean':float(np.mean([r['weighted_f1'] for r in rr])),
  'accuracy_block_sd':float(np.std(block,ddof=1)),'block_accuracy':list(map(float,block)),
  'mean_app_fit_ms':float(np.mean([c['fit_ms_median'] for c in cc])),
  'mean_app_batch_us':float(np.mean([c['batch_us_per_sample_median'] for c in cc])),
  'mean_app_single_us':float(np.mean([c['single_predict_us_median'] for c in cc]))})
for name,rows in [('application_metrics.csv',byapp),('seed_metrics.csv',byseed),('run_metrics.csv',byrun),('class_metrics.csv',classes),('predictions.csv',predictions),('overlap_audit.csv',overlap)]:csvout(name,rows)
save('summary.json',{'formal_runs':72,'technical_runs_excluded':24,'formal_inputs':2160,'per_application':byapp,'overall_descriptive':overall,'confusions':confusions,
 'timing':costs,'environment':{'python':sys.version,'sklearn':sklearn.__version__,'numpy':np.__version__,'platform':platform.platform()},
 'limits':['Three arrival-seed blocks per application. Contiguous 30-frame inputs are subsamples, not independent replicates.',
 'Overall means describe these six fixed applications, not a population-wide generalization claim.',
 'SD is sample SD across three run-group scores. No p-values or frame-level confidence intervals.',
 'Timing is a post-test local CPU benchmark, one thread, full pipeline fit/predict, not the original Xeon hardware timing.',
 'Historical feature-selection provenance incomplete. Prospective test was collected after feature/model freezing; no tuning on this test.'],
 'source_sha256':{'snapshot':sha(R/'final_snapshot.json'),'models_manifest':sha(R/'models_frozen.json'),'script':sha(Path(__file__))}})
print(json.dumps(overall,indent=2))
