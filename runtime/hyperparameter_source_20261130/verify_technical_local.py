"""Audit every raw technical run locally and compare actual RF calls with original sklearn."""
import argparse
import json
import os
from pathlib import Path
import joblib
import numpy as np
from fit import HERE,read,save,sha

def verify(root,app):
    os.environ['LIAS_APPLICATION']=app
    # The independent audit imports design at module load, so application is explicit too.
    import design
    design.APP_NAME=app
    import audit
    audit.APP_NAME=app
    local=audit.audit(root,local=True)
    remote=read(root/'independent_raw_audit.json')
    assert local==remote
    model=joblib.load(HERE/'models'/app/'RF_candidate.joblib')
    expected=read(HERE/'models'/app/'model_identity.json')['model_sha256']
    results=[]
    for c in read(root/'protocol.json')['cases']:
        r=read(root/c['id']/'summary.json')
        for q in r['RF_predictions']:
            assert q['model']=='frozen_application_RF' and q['model_sha256']==expected
            assert int(model.predict([q['input_vector']])[0])==q['prediction']
            assert np.allclose(model.predict_proba([q['input_vector']])[0],q['probabilities'],rtol=1e-13,atol=1e-13)
        results.append(dict(case=c['id'],status=r['status'],RF_calls=r['RF_calls'],actions=len(r['actions']),
                            requests=r['requests'],failure=r['failure'],restored=all(v for k,v in r['restoration'].items() if k!='files') and all(r['restoration']['files'].values())))
    result=dict(passed=True,application=app,raw_and_policy_audit_identical=True,original_sklearn_verified=True,
                actual_RF_calls=sum(r['RF_calls'] for r in results),model_sha256=expected,runs=results,
                on_demand_path_covered=sum(r['RF_calls'] for r in results)>0)
    save(root/'local_original_RF_verification.json',result)
    print(json.dumps(result))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--app',required=True);a=p.parse_args()
    verify(a.root.resolve(),a.app)
