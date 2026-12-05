"""Sequential bounded technical pipeline; never starts formal performance experiments."""
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from design import HERE,save,read,sha

def main():
    parent=HERE/'runs'/('technical_cachemem_20261123_'+secrets.token_hex(4))
    parent.mkdir(parents=True,exist_ok=False)
    (HERE/'latest_technical.txt').write_text(str(parent)+'\n')
    frozen=read(HERE/'deployment_identity.json')
    assert all(sha(HERE/n)==h for n,h in frozen.items())
    save(parent/'start.json',dict(start_unix=time.time(),pipeline_pid=os.getpid(),source_sha256=frozen,formal_started=False))
    completed=[]
    try:
        for app in ['moses','img-dnn']:
            env=dict(os.environ,LIAS_APPLICATION=app)
            root=parent/app
            command=[sys.executable,str(HERE/'run_batch.py'),'--phase','technical','--out',str(root),'--execute']
            print('[Application technical check] '+app,flush=True)
            subprocess.run(command,cwd=HERE,env=env,check=True,timeout=1500)
            subprocess.run([sys.executable,str(HERE/'audit_posthoc_v2.py'),str(root),'--out',str(root/'independent_raw_audit_v2.json')],cwd=HERE,env=env,check=True,timeout=300)
            completed.append(app)
            save(parent/'progress.json',dict(completed=completed,planned=2,physical_checks_per_application=2,formal_started=False))
        save(parent/'complete.json',dict(passed=True,applications=completed,physical_checks=4,completed_unix=time.time(),
                                        original_sklearn_verification_pending=True,formal_started=False))
        print('[Technical collection complete] Two applications, four runs; original-sklearn input verification remains pending.',flush=True)
    finally:
        save(parent/'exit.json',dict(completed_applications=completed,completed_unix=time.time(),
                                    technical_complete=(parent/'complete.json').exists(),formal_started=False))

if __name__=='__main__':main()
