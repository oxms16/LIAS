"""Reproduce fixed-parameter adaptation in the qualified native sklearn runtime."""
import json
import shutil
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from threadpoolctl import threadpool_limits

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'candidate_source'
OLD_JOB=Path('/home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/runs/DF63_20261124_v2')
sys.path.insert(0,str(SOURCE))
from common import read,save,sha,verify_vendor
from rf_inference import FrozenRF,export_forest


def main():
    local=read(HERE/'models_frozen.json')
    assert all(sha(HERE/name)==digest for name,digest in local['files'].items())
    out=HERE/'native_models';out.mkdir(exist_ok=False)
    requested=read(HERE/'protocol.json')['parameters']
    supported=RandomForestClassifier().get_params()
    dropped={k:v for k,v in requested.items() if k not in supported}
    assert dropped in ({},{'monotonic_cst':None}),dropped
    params={k:v for k,v in requested.items() if k in supported}
    assert params['n_estimators']==100 and params['random_state']==42 and params['n_jobs']==1
    # The omitted None means no active monotonic constraint in either version.
    mapping=read(OLD_JOB/'D_technical/completed_cases.json')
    for app in ['masstree','specjbb','login']:
        local_meta=read(HERE/'models'/app/'model_identity.json')
        data=np.load(HERE/'models'/app/'training_dataset.npz',allow_pickle=False)
        X,y,cases=data['X'],data['y'],data['case']
        assert X.shape==(120,10) and np.bincount(y,minlength=4).tolist()==[30]*4
        features=local_meta['RF_features'];assert data['features'].tolist()==features
        provenance=[]
        for item in local_meta['training_sources']:
            root=OLD_JOB/'D_technical'/mapping[item['case']]
            assert sha(root/'D_result.json')==item['D_result_sha256']
            assert sha(root/'frames.jsonl')==item['frames_sha256']
            result=read(root/'D_result.json');mask=cases==item['case']
            assert result['feature_order']==features
            assert np.array_equal(X[mask],np.asarray([s['input'] for s in result['samples']]))
            assert (y[mask]==result['ground_truth']).all()
            provenance.append({**item,'folder':str(root)})
        assert len(provenance)==4
        dest=out/app;dest.mkdir()
        with threadpool_limits(limits=1):
            model=RandomForestClassifier(**params);start=time.perf_counter();model.fit(X,y)
            fit_seconds=time.perf_counter()-start
            joblib.dump(model,dest/'RF_candidate.joblib',compress=3)
            export_forest(model,dest/'rf_arrays.npz')
            portable=FrozenRF(dest/'rf_arrays.npz');pred,proba,_=portable.infer(X)
            assert np.array_equal(pred,model.predict(X))
            assert np.allclose(proba,model.predict_proba(X),atol=1e-12,rtol=1e-12)
        meta={**local_meta,'model_sha256':sha(dest/'RF_candidate.joblib'),
            'RF_arrays_sha256':sha(dest/'rf_arrays.npz'),'parameters':params,
            'requested_parameters':requested,'unsupported_inactive_parameter':dropped,
            'training_sources':provenance,'training_dataset_sha256':sha(HERE/'models'/app/'training_dataset.npz'),
            'fit_seconds':fit_seconds,'fit_calls_in_this_version':1,
            'status':'NATIVE_CANDIDATE_FROZEN_BEFORE_FRESH_D36',
            'runtime':{'sklearn':sklearn.__version__,'numpy':np.__version__,'python':sys.version}}
        save(dest/'model_identity.json',meta)
    frozen={p.relative_to(HERE).as_posix():sha(p) for p in out.rglob('*') if p.is_file()}
    save(HERE/'native_models_frozen.json',{'passed':True,'files':frozen,'fit_calls':3,
        'reason':'Qualified server sklearn differs from local; native training avoids cross-version pickle inference',
        'unsupported_inactive_parameter':dropped,'before_any_fresh_evaluation':True})
    replays={}
    formal=read(OLD_JOB/'D_formal/completed_cases.json')
    for app in ['masstree','specjbb','login']:
        inputs=[];truth=[];old=[]
        for cid,relative in formal.items():
            p=OLD_JOB/'D_formal'/relative;r=read(p/'D_result.json')
            if r['application']!=app:continue
            inputs.extend(s['input'] for s in r['samples'])
            truth.extend([r['ground_truth']]*len(r['samples']))
            old.extend(s['prediction'] for s in r['samples'])
        forest=FrozenRF(out/app/'rf_arrays.npz');y,p,_=forest.infer(inputs)
        model=joblib.load(out/app/'RF_candidate.joblib')
        assert np.array_equal(y,model.predict(inputs)) and np.allclose(p,model.predict_proba(inputs),atol=1e-12,rtol=1e-12)
        local_pred,_,_=FrozenRF(HERE/'models'/app/'rf_arrays.npz').infer(inputs)
        confusion=np.zeros((4,4),dtype=int);np.add.at(confusion,(truth,y),1)
        replays[app]={'old_accuracy':float(np.mean(np.asarray(old)==truth)),
            'native_adapted_accuracy':float(np.mean(y==truth)),'native_confusion':confusion.tolist(),
            'local_and_native_predictions_equal':bool(np.array_equal(local_pred,y)),
            'scope':'Already inspected prior D36, diagnostic replay only'}
        for name in ['RF_candidate.joblib','rf_arrays.npz','model_identity.json']:
            shutil.copyfile(out/app/name,SOURCE/'models'/app/name)
    save(HERE/'native_development_replay.json',{'applications':replays,'fresh_test':False,'new_hardware_runs':False})
    plan=read(HERE/'fresh_D36_input.json')
    for row in plan['rows']:
        app=row['case']['application'];meta=read(out/app/'model_identity.json')
        row['case']['RF_model_sha256']=meta['model_sha256']
    save(HERE/'fresh_D36_input.json',plan)
    protocol=read(HERE/'fresh_D36_protocol.json')
    protocol.update(model_runtime={'sklearn':sklearn.__version__,'numpy':np.__version__},
        unsupported_inactive_parameter=dropped,old_local_candidate_preserved=True)
    save(HERE/'fresh_D36_protocol.json',protocol)
    original=Path('/home/zhaoanbang/lias_revision/six_lc_df_20261124_v1/paper_remaining_20261123')
    expected={f'models/{app}/{n}' for app in ['masstree','specjbb','login']
              for n in ['RF_candidate.joblib','rf_arrays.npz','model_identity.json']}
    differences={p.relative_to(SOURCE).as_posix() for p in SOURCE.rglob('*') if p.is_file()
        and '__pycache__' not in p.parts and p.suffix!='.pyc' and sha(p)!=sha(original/p.relative_to(SOURCE))}
    assert differences==expected,differences
    verify_vendor()
    artifacts=[p for root in [SOURCE,HERE/'historical_models'] for p in root.rglob('*')
               if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc']
    artifacts += [HERE/n for n in ['d_recognition_retest.py','start_fresh_D.py','fresh_D36_input.json',
        'fresh_D36_protocol.json','native_models_frozen.json']]
    save(HERE/'fresh_execution_identity.json',{'files':{p.relative_to(HERE).as_posix():sha(p) for p in artifacts},
        'only_model_files_changed_in_execution_package':sorted(differences),'new_hardware_started':False,
        'native_models_qualified':True})
    print(json.dumps({'native_models_ready':True,'sklearn':sklearn.__version__,
        'replay':replays,'fresh_formal_runs':36,'technical_runs':12,'hardware_started':False}))


if __name__=='__main__':main()
