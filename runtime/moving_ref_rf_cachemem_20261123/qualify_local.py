"""Freeze locally reaudited cache/memory technical checks for formal execution."""
import argparse
from pathlib import Path
from design import HERE,read,save,sha
from verify_frozen import check


def main(root):
    parent=check()
    completion=read(root/'complete.json')
    assert completion['passed'] and completion['physical_checks']==4
    assert completion['applications']==['moses','img-dnn']
    identity=read(HERE/'deployment_identity.json')
    assert all(sha(HERE/name)==digest for name,digest in identity.items())
    evidence=[]
    for app in completion['applications']:
        folder=root/app
        local=read(folder/'local_original_RF_verification_v2.json')
        raw=read(folder/'independent_raw_audit_v2.json')
        assert local['passed'] and local['source_snapshot_verified'] and local['original_sklearn_verified']
        assert local['runs']==2 and raw['passed'] and read(folder/'batch_summary.json')['all_passed']
        cases=read(folder/'protocol.json')['cases']
        assert {case['external'] for case in cases}=={'cache','memory'}
        assert all(read(folder/case['id']/'pressure_cleanup.json')['restored'] for case in cases)
        evidence.append(dict(application=app,local=local,totals=raw['totals']))
    result=dict(passed=True,applications=completion['applications'],physical_checks=4,
                technical_run=root.name,source_identity=identity,parent_frozen_verification=parent,evidence=evidence)
    save(HERE/'technical_qualification.json',result)
    print({'passed':True,'physical_checks':4,'formal_ready':True})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);args=parser.parse_args()
    main(args.root.resolve())
