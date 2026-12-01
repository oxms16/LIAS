"""Verify complete RF/FM technical data with the original local sklearn forests."""
import argparse
import json
import os
import sys
from pathlib import Path

def main(a):
    os.environ['LIAS_APPLICATION']=a.app
    runtime=Path(__file__).resolve().parent.parent/'real_be_rf_three_apps_20261122'
    sys.path.insert(0,str(runtime))
    from design import read,save,sha
    from audit import audit
    root=a.root.resolve()
    local=audit(root,official=True)
    remote=read(root/'read_only_audit.json')
    assert {k:v for k,v in local.items() if k!='official_model_verified'}=={k:v for k,v in remote.items() if k!='official_model_verified'}
    assert local['official_model_verified']
    for name,digest in read(root/'manifest.json')['source_identities']['new_sources'].items():
        assert sha(runtime/name)==digest==sha(root/'source_snapshot'/name)
    result=dict(passed=True,application=a.app,local_original_RF_verified=True,
                actual_RF_calls=local['totals']['RF_calls'],raw_and_policy_audit_identical=True,
                totals=local['totals'],models_unchanged=True)
    save(root/'local_original_RF_verification.json',result)
    print(json.dumps(result))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--app',required=True);main(p.parse_args())
