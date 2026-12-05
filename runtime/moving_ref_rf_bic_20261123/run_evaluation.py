"""Sequential three-application B/I/C batch after signed technical qualification."""
import json
import os
import secrets
import subprocess
import sys
import time

from design import HERE, read, save, sha


def main():
    qualification=read(HERE/'technical_qualification.json')
    assert qualification['passed'] and qualification['applications']==['xapian','moses','img-dnn']
    expected=read(HERE/'deployment_identity.json')
    assert all(sha(HERE/name)==digest for name,digest in expected.items())
    parent=HERE/'runs'/('evaluation_20261123_'+secrets.token_hex(4))
    parent.mkdir(parents=True,exist_ok=False)
    (HERE/'latest_evaluation.txt').write_text(str(parent)+'\n')
    save(parent/'start.json',dict(start_unix=time.time(),source_sha256=expected,
                                  qualification=qualification,planned=90,completed=0))
    completed=[]
    try:
        for app in ['xapian','moses','img-dnn']:
            env=dict(os.environ,LIAS_APPLICATION=app)
            root=parent/app
            print('[B/I/C evaluation] '+app,flush=True)
            subprocess.run([sys.executable,str(HERE/'run_batch.py'),'--phase','evaluation',
                            '--out',str(root),'--execute'],cwd=HERE,env=env,check=True)
            subprocess.run([sys.executable,str(HERE/'audit.py'),str(root),'--out',
                            str(root/'independent_raw_audit.json')],cwd=HERE,env=env,check=True)
            completed.append(app)
            save(parent/'progress.json',dict(completed_applications=completed,
                                             completed_runs=sum(read(parent/name/'batch_summary.json')['completed']
                                                                for name in completed),planned=90))
        save(parent/'complete.json',dict(passed=True,applications=completed,planned=90,
                                        completed=90,completed_unix=time.time()))
        print('[B/I/C evaluation complete] 90/90; independent raw-data audits passed for every application.',flush=True)
    finally:
        save(parent/'exit.json',dict(completed_applications=completed,
                                     completed_unix=time.time(),complete=(parent/'complete.json').exists()))


if __name__=='__main__':main()
