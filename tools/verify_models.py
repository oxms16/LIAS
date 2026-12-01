"""Compare portable forest exports against original sklearn models on training inputs.

This verifies export equivalence, NOT held-out classification accuracy.
"""
import importlib.util,json,sys
from pathlib import Path
import joblib
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('forest_export',ROOT/'runtime/rf_return_20261122/rf_inference.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

def main():
    result=[]
    families=[('system_three_apps',ROOT/'runtime/hyperparameter_source_20261130/models'),
              ('adapted_three_apps',ROOT/'runtime/d_rf_adaptation_20261128_v1/models')]
    for family,folder in families:
        for app in sorted(folder.iterdir()):
            if not app.is_dir():continue
            data=np.load(app/'training_dataset.npz',allow_pickle=False)
            candidates=[data[k] for k in data.files if data[k].ndim==2 and data[k].shape[1]==10]
            if len(candidates)!=1:raise ValueError((app.name,data.files))
            x=candidates[0]
            original=joblib.load(app/'RF_candidate.joblib')
            predicted,prob,_votes=module.FrozenRF(app/'rf_arrays.npz').infer(x)
            assert np.array_equal(predicted,original.predict(x)),app
            assert np.allclose(prob,original.predict_proba(x),rtol=0,atol=1e-12),app
            result.append({'family':family,'application':app.name,'rows':len(x),'equivalent':True})
    out=ROOT/'reproduced';out.mkdir(exist_ok=True)
    (out/'model_export_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
