"""Verify every newly acquired prediction with the original sklearn1.8 model, no fit."""
import argparse
from pathlib import Path
import joblib
import numpy as np
import sklearn
from threadpoolctl import threadpool_limits
from design import HERE,read,save,sha
from audit import audit


def main(root,stamp,out):
    assert not out.exists();m=read(HERE/'model_identity.json')
    assert sklearn.__version__==m['export_runtime']['sklearn'] and np.__version__==m['export_runtime']['numpy']
    checkpoint=read(stamp);raw=audit(root,live=False)
    assert raw==read(root/'read_only_audit.json') and sha(root/'read_only_audit.json')==checkpoint['audit_sha256']
    assert raw['totals']==checkpoint['totals']
    predictions=[r for c in read(root/'protocol.json')['cases'] for r in read(root/c['id']/'predictions.json')]
    x=np.asarray([r['input_vector'] for r in predictions],dtype=np.int64)
    before=sha(HERE/'SVM_candidate.joblib');assert before==m['model_sha256']
    with threadpool_limits(limits=1):
        model=joblib.load(HERE/'SVM_candidate.joblib');official=model.predict(x)
        model[-1].decision_function_shape='ovo';decisions=model[-1].decision_function(model[0].transform(x))
    assert np.array_equal(official,np.array([r['prediction'] for r in predictions]))
    actual=np.array([r['decision'] for r in predictions]);assert np.allclose(decisions,actual,rtol=1e-10,atol=1e-10)
    assert sha(HERE/'SVM_candidate.joblib')==before
    result=dict(passed=True,phase=raw['phase'],official_model_verified=True,acquisition_root=checkpoint['root'],
        source_identities=read(root/'manifest.json')['source_identities'],audit_sha256=sha(root/'read_only_audit.json'),
        totals=raw['totals'],samples=len(x),maximum_decision_error=float(np.max(np.abs(decisions-actual))),
        model_sha256=before,training_on_new_data=False,source_files_unchanged=True)
    save(out,result);print(__import__('json').dumps({k:v for k,v in result.items() if k!='source_identities'}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--stamp',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();main(a.root.resolve(),a.stamp.resolve(),a.out.resolve())
