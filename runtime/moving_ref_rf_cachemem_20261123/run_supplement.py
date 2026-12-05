"""Run the 36 qualified cache/memory supplement cases, preserving all outcomes."""
import os
import secrets
import subprocess
import sys
import time

from design import HERE,read,save,sha
from verify_frozen import check


def main():
    check()
    qualification=read(HERE/'technical_qualification.json')
    identity=read(HERE/'deployment_identity.json')
    assert qualification['passed'] and qualification['applications']==['moses','img-dnn']
    assert qualification['source_identity']==identity
    assert all(sha(HERE/name)==digest for name,digest in identity.items())
    assert not (HERE/'started.json').exists()
    root=HERE/'runs'/('supplement36_20261123_'+secrets.token_hex(4))
    root.mkdir(parents=True,exist_ok=False)
    (HERE/'latest_formal.txt').write_text(str(root)+'\n')
    started=dict(start_unix=time.time(),run=root.name,planned=36,source_identity=identity,
                 parent_batch='evaluation_20261123_3471634e',qualification=qualification)
    save(HERE/'started.json',started);save(root/'start.json',started)
    completed=[]
    try:
        for app in ['moses','img-dnn']:
            env=dict(os.environ,LIAS_APPLICATION=app)
            folder=root/app
            print('[Supplement] '+app+' request growth plus cache/memory stress, 18 runs',flush=True)
            subprocess.run([sys.executable,str(HERE/'run_batch.py'),'--phase','evaluation',
                            '--out',str(folder),'--execute'],cwd=HERE,env=env,check=True)
            subprocess.run([sys.executable,str(HERE/'audit_posthoc_v2.py'),str(folder),'--out',
                            str(folder/'independent_raw_audit_v2.json')],cwd=HERE,env=env,check=True)
            completed.append(app)
            save(root/'progress.json',dict(completed_applications=completed,completed_runs=18*len(completed),planned=36))
        save(root/'complete.json',dict(passed=True,applications=completed,completed=36,planned=36,completed_unix=time.time()))
        print('[Supplement complete] 36/36; raw-data and restoration audits passed.',flush=True)
    finally:
        save(root/'exit.json',dict(completed_applications=completed,complete=(root/'complete.json').exists(),completed_unix=time.time()))


if __name__=='__main__':main()
