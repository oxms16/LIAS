# Models and refitting

The ordered features, labels, run IDs and training matrices are included for six
RF models. System experiments for Xapian/Moses/Img-dnn use the frozen model family
copied under `runtime/hyperparameter_source_20261130/models/`. This convenient
model-data location does not mean every system result was collected on Nov 30.
Masstree/Specjbb/Login adaptation is under
`runtime/d_rf_adaptation_20261128_v1/models/`, with original native-runtime models
preserved under `native_models/`.

`tools/verify_models.py` checks prediction and probability equivalence between
the frozen sklearn model and the exported array inference implementation for all
six training matrices. It checks serialization, not held-out accuracy.

To inspect/reproduce fixed-parameter training without overwriting original models:

```bash
python tools/train_rf.py --model-dir runtime/d_rf_adaptation_20261128_v1/models/login --out reproduced/refit_login
```

This command uses only the saved training matrix and the frozen model's parameters.
It performs one fit, writes the library version, hashes and parameters, and does
not optimize on the supplied test results. A newly serialized model has its own
identity. Byte identity across scikit-learn versions is not assumed. Repeated
execution requires a new output directory.

Original feature-selection/profiling procedures are separate from this refit.
See the artifact map and known gaps; refitting a frozen ten-feature model does
not reproduce selection from a larger counter candidate pool.
