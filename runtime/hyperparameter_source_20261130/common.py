"""Qualified parsers and signal definitions with a frozen application-specific RF."""
import sys
from design import HERE,ROOT,APP_NAME,PREP,OLD,read,save,sha
sys.path.insert(0,str(PREP))
from be_readiness import command,inspect,IMAGE,ASSETS
from mechanisms import partition,cpu_set
from signals_live import Signals
sys.path.insert(0,str(OLD))
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf
sys.path.insert(0,str(HERE))
META=read(HERE/'models'/APP_NAME/'model_identity.json')
MODEL=HERE/'models'/APP_NAME/'RF_candidate.joblib'
RF_FEATURES=META['RF_features']
def load_base():
    import base
    return base
def asset_check():
    assert sha(MODEL)==META['model_sha256']
    assert sha(HERE/'models'/APP_NAME/'rf_arrays.npz')==META['array_sha256']
    for image in {IMAGE,read(HERE/'integration_protocol.json')['stress_image']}:
        assert command(['docker','image','inspect','--format','{{.Id}}',image]).strip()==image
