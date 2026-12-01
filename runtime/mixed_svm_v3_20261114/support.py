"""Qualified Linux runtime and original model; no workloads at import."""
import sys
from design import HERE,ROOT,CORE,LOAD,PRIOR,SOURCES,read,save,sha,parameters,FEATURES
sys.path.insert(0,str(LOAD))
import experiment as load
from common import command,inspect,load_base,asset_check,MODEL,RF_FEATURES

sys.path.insert(0,str(PRIOR));sys.path.insert(0,str(HERE))
assert RF_FEATURES==FEATURES
def identities():
    deps=[CORE/'runtime.py',PRIOR/'atomic_io.py',PRIOR/'clock_guard.py']
    return dict(new_sources={n:sha(HERE/n) for n in SOURCES},shared=load.identities(),
                dependencies={str(p.relative_to(ROOT)):sha(p) for p in deps},model_sha256=sha(HERE/'SVM_candidate.joblib'),legacy_model_sha256=sha(MODEL))
def state():
    from pathlib import Path
    r=load.state();r['cpu_pmu_mux_interval_ms']=Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()
    for key,label in [('typed_pressure','lias.typed_pressure'),('typed_witness','lias.typed_source'),
                      ('source_pressure','lias.eie_validation'),('joint_witness','lias.joint_witness')]:
        r[key]=command(['docker','ps','-aq','--filter','label='+label]).strip()
    return r
def require_idle(r):
    load.require_idle(r)
    assert not any(r[k] for k in ['typed_pressure','typed_witness','source_pressure','joint_witness'])
protocol=parameters
