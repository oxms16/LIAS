"""Independent-workflow safeguards using labelled synthetic unit fixtures only."""
import json
import tempfile
from pathlib import Path
import numpy as np
import freeze_tau as selector
from run_cases import cases
from common import protocol,save


def check():
    p=protocol();cal=cases(p,'calibration');evaluation=cases(p,'evaluation')
    assert len(cal)==6 and len(evaluation)==12
    assert {c['seed'] for c in cal}.isdisjoint(c['seed'] for c in evaluation)
    assert all({c['mode'] for c in evaluation if c['seed']==s}=={'A','B','C','I'} for s in p['evaluation_seeds'])
    assert all(p['low_qps']*c['switch_seconds']+c['high_qps']*c['high_seconds']==234000 for c in evaluation)
    original=selector.identities;selector.identities=lambda:{'fixture':'unit-only'}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);out=root/'tau.json'
            save(root/'protocol.json',{**p,'phase':'calibration','cases':cal})
            save(root/'manifest.json',{'source_identities':{'fixture':'unit-only'}})
            save(root/'batch_summary.json',{'all_passed':True,'completed':6})
            for case in cal:
                d=root/case['id'];d.mkdir()
                save(d/'summary.json',{'status':'passed','high_iie_values':[0.,1.,2.,3.],
                  'high_violation_ratio_10ms':0. if case['high_qps']<=1200 else .5})
            selector.freeze(root,out);r=json.loads(out.read_text())
            assert r['highest_profiled_safe_qps']==1200 and np.isclose(r['tau'],np.quantile([0.,1.,2.,3.]*2,.95))
            try:selector.freeze(root,out)
            except FileExistsError:pass
            else:raise AssertionError('Allowed frozen threshold overwrite')
            for case in cal:
                f=root/case['id']/'summary.json';r=json.loads(f.read_text());r['high_violation_ratio_10ms']=1.;save(f,r)
            try:selector.freeze(root,root/'no_safe_tau.json')
            except RuntimeError:pass
            else:raise AssertionError('Selected tau despite no safe calibration level')
            assert not (root/'no_safe_tau.json').exists() and (root/'no_safe_tau.failed.json').exists()
    finally:selector.identities=original
    print(json.dumps({'passed':True,'fixture_role':'unit-only synthetic data, not experiment results',
     'checks':['6cal/12balancedmode cases','disjoint arrival seeds','matched234000request budgets',
      'highest tested safe level only','no threshold overwrite','no-safe stops before evaluation']}))


if __name__=='__main__':check()
