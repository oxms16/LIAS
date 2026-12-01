"""Reaudit downloaded new-formula runs and compare genuine RF calls to sklearn."""
import argparse
import json
import os
from pathlib import Path

import joblib
import numpy as np


def main(root, app):
    os.environ['LIAS_APPLICATION']=app
    from design import HERE,read,save,sha
    from audit_posthoc_v2 import audit
    local=audit(root,local=True)
    assert local==read(root/'independent_raw_audit_v2.json')
    model=joblib.load(HERE/'models'/app/'RF_candidate.joblib')
    identity=read(HERE/'models'/app/'model_identity.json')
    calls=0
    for case in read(root/'protocol.json')['cases']:
        summary=read(root/case['id']/'summary.json')
        for rf in summary['RF_predictions']:
            assert rf['model_sha256']==identity['model_sha256']
            assert int(model.predict([rf['input_vector']])[0])==rf['prediction']
            assert np.allclose(model.predict_proba([rf['input_vector']])[0],rf['probabilities'],rtol=1e-13,atol=1e-13)
            calls+=1
    output=dict(passed=True,application=app,runs=len(local['runs']),requests=local['totals']['requests'],
                actual_RF_calls=calls,original_sklearn_verified=True,
                audit_version=local['audit_version'],retroactive_qualification_count=local['totals']['retroactive_qualification_count'],
                source_snapshot_verified=all(sha(root/'source_snapshot'/name)==digest
                    for name,digest in read(root/'manifest.json')['source_identities']['new_sources'].items()))
    save(root/'local_original_RF_verification_v2.json',output)
    print(json.dumps(output))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--app',choices=['xapian','moses','img-dnn'],required=True)
    args=parser.parse_args()
    main(args.root.resolve(),args.app)
