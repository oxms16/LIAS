"""Score complete independent runs using pre-frozen local model files."""
import argparse,csv,hashlib,json
from pathlib import Path
import joblib
import numpy as np
from sklearn.metrics import accuracy_score,classification_report,confusion_matrix,f1_score
from threadpoolctl import threadpool_limits

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
def metric(y,p):
 return {'n':len(y),'accuracy':accuracy_score(y,p),'macro_f1':f1_score(y,p,labels=[0,1,2,3],average='macro',zero_division=0),
 'weighted_f1':f1_score(y,p,average='weighted',zero_division=0),
 'confusion':confusion_matrix(y,p,labels=[0,1,2,3]).tolist(),
 'per_class':classification_report(y,p,labels=[0,1,2,3],output_dict=True,zero_division=0)}
def main():
 a=argparse.ArgumentParser();a.add_argument('--formal',type=Path,required=True);a.add_argument('--models',type=Path,default=Path(__file__).parent/'prospective_v1');a.add_argument('--out',type=Path,required=True);args=a.parse_args()
 manifest=json.loads((args.models/'models_frozen.json').read_text(encoding='utf-8'))
 completed=json.loads((args.formal/'completed_cases.json').read_text(encoding='utf-8'))
 assert len(completed)==72,'Final report requires every planned formal run; preserve incomplete status separately'
 args.out.mkdir(parents=True,exist_ok=False)
 registry={}
 for m in manifest:
  p=args.models/m['file'];assert sha(p)==m['sha256'];registry[m['application'],m['model']]=(joblib.load(p),m)
 predictions=[];runmetrics=[];seen=set()
 with threadpool_limits(limits=1):
  for case,folder in completed.items():
   r=json.loads((args.formal/folder/'D_result.json').read_text(encoding='utf-8'))
   c=json.loads((args.formal/folder/'case.json').read_text(encoding='utf-8'))
   app=r['application'];seed=c['seed'];label=r['ground_truth'];key=(app,seed,label)
   assert seed in [1260501,1260503,1260505] and key not in seen;seen.add(key)
   assert r['passed'] and len(r['samples'])==30
   X=np.array([v['input'] for v in r['samples']],dtype=float);assert X.shape==(30,10) and np.isfinite(X).all()
   for (modelapp,name),(model,meta) in registry.items():
    if modelapp!=app:continue
    assert r['feature_order']==meta['features'],'Feature order mismatch'
    pred=model.predict(X).astype(int);y=np.full(len(pred),label)
    runmetrics.append({'application':app,'seed':seed,'case':case,'label':label,'model':name,**metric(y,pred)})
    predictions.extend({'application':app,'seed':seed,'case':case,'sample':i,'true':label,'model':name,'pred':int(v)} for i,v in enumerate(pred))
 summary=[];grouped=[]
 for app,name in registry:
  rows=[r for r in predictions if r['application']==app and r['model']==name]
  assert len(rows)==360
  summary.append({'application':app,'model':name,**metric([r['true'] for r in rows],[r['pred'] for r in rows])})
  for seed in [1260501,1260503,1260505]:
   rr=[r for r in rows if r['seed']==seed];assert len(rr)==120
   grouped.append({'application':app,'model':name,'seed':seed,**metric([r['true'] for r in rr],[r['pred'] for r in rr])})
 save(args.out/'metrics.json',{'applications':summary,'run_groups':grouped,'per_run':runmetrics,
 'scope':'Descriptive per-application estimates and three independent run groups. No sample-level CI. RF_table and RF_system_refit are distinct models.'})
 with (args.out/'predictions.csv').open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(predictions[0]));w.writeheader();w.writerows(predictions)
 print(json.dumps({'formal_runs':len(seen),'predictions':len(predictions),'application_model_pairs':len(summary)}))
if __name__=='__main__':main()
