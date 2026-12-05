"""Export immutable model parameters locally; never fit, retune or replace a model."""
import json
import hashlib
from pathlib import Path
import numpy as np
import joblib
import sklearn
from sklearn.svm import SVC
from threadpoolctl import threadpool_limits
from svm_inference import FrozenSVM

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    target=HERE/'svm_arrays.npz';assert not target.exists()
    source=HERE/'SVM_candidate.joblib'
    assert sha(source)=='d4d115b005e524340180f3ceaae7196ced828c8c87315d0a8199455e0d45d298'
    assert sklearn.__version__=='1.8.0' and np.__version__=='2.2.6'
    model=joblib.load(source);scaler,svc=model[0],model[1]
    assert isinstance(svc,SVC) and svc.kernel=='rbf' and not svc.break_ties and not svc.probability
    np.savez_compressed(target,mean=scaler.mean_,scale=scaler.scale_,support=svc.support_vectors_,dual=svc.dual_coef_,
                        intercept=svc.intercept_,n_support=svc.n_support_,classes=svc.classes_,gamma=np.array(svc._gamma))
    cohorts=['20261113_\u51bb\u7ed3\u5206\u7c7b\u6a21\u578b\u65b0\u8fd0\u884c36\u6b21\u7ed3\u679c','20261113_\u51bb\u7ed3\u6a21\u578b\u8bad\u7ec3\u591648\u6b21\u7ed3\u679c','20261113_\u51bb\u7ed3\u6a21\u578b\u8bad\u7ec3\u591648\u6b21\u77ed\u9a8c\u6536']
    vectors=[];cohort_counts={}
    for name in cohorts:
        root=PROJECT/'revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55'/name/'original/original_job/data'
        n=0
        for p in root.glob('*/predictions.json'):
            rows=json.loads(p.read_text(encoding='utf-8'));vectors.extend(r['input_vector'] for r in rows);n+=len(rows)
        cohort_counts[name]=n
    historic=np.asarray(vectors,dtype=np.int64);assert len(historic)==8577
    rng=np.random.default_rng(20261114)
    synthetic=np.rint(historic[rng.integers(len(historic),size=1000)]*rng.uniform(.1,3.,size=(1000,10))).astype(np.int64)
    x=np.vstack([historic,synthetic])
    with threadpool_limits(limits=1):
        expected=model.predict(x)
        svc.decision_function_shape='ovo';official=svc.decision_function(scaler.transform(x));svc.decision_function_shape='ovr'
        portable=FrozenSVM();pred,decision,votes=portable.infer(x)
    assert np.array_equal(pred,expected)
    assert np.allclose(decision,official,rtol=1e-10,atol=1e-10),float(np.max(np.abs(decision-official)))
    fixture=HERE/'portable_parity_fixture.npz'
    np.savez_compressed(fixture,x=x,prediction=expected,decision=official)
    features=json.loads((HERE.parent/'classifier_unseen_20261113/model_identity.json').read_text(encoding='utf-8'))['feature_order']
    m=dict(model_sha256=sha(source),array_sha256=sha(target),fixture_sha256=sha(fixture),feature_order=features,
        export_runtime=dict(sklearn=sklearn.__version__,numpy=np.__version__),training_rows=1206,training_seeds=[2501,2502,2503],
        parity_historical_counts=cohort_counts,parity_synthetic_rows=1000,parity_rows=len(x),maximum_decision_error=float(np.max(np.abs(decision-official))),
        classes=[0,1,2,3],kernel='rbf',gamma=float(svc._gamma),n_support=svc.n_support_.tolist(),break_ties=False,
        scope='Exact frozen parameter export and prediction parity only; no training or correctness-based selection. Counter feature order/units unchanged.')
    (HERE/'model_identity.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    assert sha(source)==m['model_sha256']
    print(json.dumps(dict(passed=True,parity_rows=len(x),maximum_decision_error=m['maximum_decision_error'])))


if __name__=='__main__':main()
