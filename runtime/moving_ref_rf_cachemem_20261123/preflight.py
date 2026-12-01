"""Import the complete runtime and verify model/ownership/PMU prerequisites before launch."""
import os
import subprocess
import sys
from design import HERE,read,sha,save

def main():
    expected=read(HERE/'deployment_identity.json')
    assert all(sha(HERE/n)==h for n,h in expected.items())
    code="import numpy,case_engine,audit_posthoc_v2,support; s=support.state(); support.require_idle(s); support.asset_check(); assert s['cpu_pmu_mux_interval_ms']=='4'; support.identities(); print('runtime/model/idle/PMU passed')"
    for app in ['moses','img-dnn']:
        subprocess.run([sys.executable,'-c',code],cwd=HERE,env=dict(os.environ,LIAS_APPLICATION=app),check=True,timeout=60)
    save(HERE/'preflight_ready.json',dict(passed=True,python=sys.executable,source_identity=expected,applications=2))
if __name__=='__main__':main()
