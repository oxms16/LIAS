"""Refit one recorded RF using its frozen parameters and training-only matrix.

Produces a NEW model identity; never overwrites the released original model.
Run examples are in docs/MODELS.md.
"""
import argparse,hashlib,json
from pathlib import Path
import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from threadpoolctl import threadpool_limits

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--model-dir',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();source=a.model_dir.resolve();out=a.out.resolve()
    if out==source or source in out.parents:raise ValueError('Output must be outside frozen model directory')
    frozen=joblib.load(source/'RF_candidate.joblib');params=frozen.get_params()
    params={k:v for k,v in params.items() if k in RandomForestClassifier().get_params()}
    d=np.load(source/'training_dataset.npz',allow_pickle=False);X,y=d['X'],d['y']
    assert X.ndim==2 and X.shape[1]==10 and len(y)==len(X) and set(y)=={0,1,2,3}
    assert params['n_estimators']==100 and params['random_state']==42 and params['n_jobs']==1
    out.mkdir(parents=True,exist_ok=False)
    with threadpool_limits(limits=1):model=RandomForestClassifier(**params).fit(X,y)
    joblib.dump(model,out/'RF_refit.joblib')
    result={'training_rows':len(y),'parameters':params,'sklearn_version':sklearn.__version__,
        'dataset_sha256':sha(source/'training_dataset.npz'),'frozen_model_sha256':sha(source/'RF_candidate.joblib'),
        'refit_sha256':sha(out/'RF_refit.joblib'),'training_prediction_agreement':float(np.mean(model.predict(X)==frozen.predict(X))),
        'scope':'Refit on recorded training-only inputs; no test data, selection, tuning, or new accuracy claim'}
    (out/'training_record.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result))

if __name__=='__main__':main()
