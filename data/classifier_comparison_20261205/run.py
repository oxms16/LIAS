"""Archived Table classifier reproduction. Fixed settings, no tuning or filtering."""
import sys, json, csv, hashlib, platform, importlib.util, warnings
from pathlib import Path
from time import perf_counter
import numpy as np
import sklearn
from sklearn.base import clone
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.svm import SVC
from sklearn.neural_network import MLPClassifier
from sklearn.neighbors import KNeighborsClassifier
from sklearn.metrics import accuracy_score, f1_score, classification_report, confusion_matrix
from threadpoolctl import threadpool_limits

ROOT=Path('D:/TPDS'); OUT=Path(__file__).parent
P=ROOT/'TPDS_\u5e08\u5144\u6bd5\u8bbe'
spec=importlib.util.spec_from_file_location('audit', P/'experiments/offline_20261031/run_offline_audit.py')
audit=importlib.util.module_from_spec(spec); spec.loader.exec_module(audit)
protocol=json.loads((P/'experiments/offline_20261031/protocol.json').read_text(encoding='utf-8'))
features=json.loads((P/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55/20261031/results_v1/summary.json').read_text(encoding='utf-8'))['features']
models={'LR':LogisticRegression(max_iter=1000), 'DT':DecisionTreeClassifier(random_state=42),
 'RF':RandomForestClassifier(n_estimators=30,max_depth=10,random_state=42),
 'SVM':SVC(kernel='rbf',gamma='auto'), 'MLP':MLPClassifier(hidden_layer_sizes=(64,32),max_iter=1000,random_state=42),
 'KNN':KNeighborsClassifier(n_neighbors=5)}
design={'purpose':'Reproduce archived six-model table and evaluate every predefined run-held-out split',
 'source_protocol':protocol,'features':features,'parameters':{k:v.get_params() for k,v in models.items()},
 'tuning':'None. Original explicit settings plus installed sklearn defaults. No selection using results.',
 'timing':'single thread; fit repeated 3 times; batch and single-row predict repeated 20 times after warmup; excludes scaler',
 'limits':['Historical feature selection not nested; nominal stage labels; only four Moses runs',
 'Local timing does not reproduce original hardware timing; library defaults may differ',
 'Overlapping held-out folds are not independent repetitions; no sample-level confidence interval']}
(OUT/'protocol.json').write_text(json.dumps(design,ensure_ascii=False,indent=2),encoding='utf-8')
X=[]; manifest=[]
for name in protocol['runs_in_legacy_order']:
 p=P/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55/20261031/inputs'/name/'events.txt'
 a,checks=audit.strict_parse(p,features,180); X.append(a)
 manifest.append({'run':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),**checks})
X=np.concatenate(X); y=np.tile(np.repeat([0,1,0,2,0,3],30),4); groups=np.repeat(np.arange(4),180); idx=np.arange(720)
splits=[('random80_20',*train_test_split(idx,test_size=.2,random_state=42))]
for loop in [0,1]:
 tr=[i for i,n in enumerate(protocol['runs_in_legacy_order']) if n.endswith('loop'+str(loop))]
 splits.append((f'loop{loop}_train',idx[np.isin(groups,tr)],idx[~np.isin(groups,tr)]))
for g in range(4): splits.append((f'hold_run{g}',idx[groups!=g],idx[groups==g]))
rows=[]; details=[]; predictions=[]; timing=[]
with threadpool_limits(limits=1):
 for split,tr,te in splits:
  if split!='random80_20': assert not set(groups[tr]) & set(groups[te])
  scaler=StandardScaler(); A=scaler.fit_transform(X[tr]); B=scaler.transform(X[te])
  for name,base in models.items():
   fits=[]; captured=[]
   for repeat in range(3):
    model=clone(base)
    with warnings.catch_warnings(record=True) as w:
     warnings.simplefilter('always'); start=perf_counter(); model.fit(A,y[tr]); fits.append((perf_counter()-start)*1000)
    captured.extend(str(z.message) for z in w)
   pred=model.predict(B); batch=[]; single=[]
   model.predict(B[:1])
   for repeat in range(20):
    start=perf_counter(); model.predict(B); batch.append((perf_counter()-start)*1e6/len(B))
    start=perf_counter(); model.predict(B[repeat%len(B):repeat%len(B)+1]); single.append((perf_counter()-start)*1e6)
   row={'split':split,'model':name,'n_train':len(tr),'n_test':len(te),'accuracy':accuracy_score(y[te],pred),
    'weighted_f1':f1_score(y[te],pred,average='weighted'),'macro_f1':f1_score(y[te],pred,average='macro'),
    'train_ms':float(np.median(fits)),'batch_us_per_sample':float(np.median(batch)),'single_predict_us':float(np.median(single))}
   rows.append(row); details.append({**row,'warnings':captured,'train_groups':sorted(set(groups[tr].tolist())),
    'test_groups':sorted(set(groups[te].tolist())),'confusion_matrix':confusion_matrix(y[te],pred,labels=[0,1,2,3]).tolist(),
    'per_class':classification_report(y[te],pred,labels=[0,1,2,3],output_dict=True,zero_division=0)})
   predictions.extend({'split':split,'model':name,'run':int(groups[j]),'sample':int(j%180),'true':int(y[j]),'pred':int(v)} for j,v in zip(te,pred))
   timing.append({'split':split,'model':name,'fit_ms':fits,'batch_us_per_sample':batch,'single_predict_us':single})
   print(split,name,round(row['accuracy'],6),flush=True)
def csvout(name,data):
 with (OUT/name).open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(data[0])); w.writeheader(); w.writerows(data)
csvout('metrics.csv',rows); csvout('predictions.csv',predictions)
(OUT/'results.json').write_text(json.dumps({'environment':{'python':sys.version,'sklearn':sklearn.__version__,'numpy':np.__version__,'platform':platform.platform()},'manifest':manifest,'results':details,'timing':timing,'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},ensure_ascii=False,indent=2),encoding='utf-8')
