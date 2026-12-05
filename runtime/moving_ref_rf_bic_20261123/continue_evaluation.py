"""Continue the qualified 90-run matrix after a posthoc-audit false positive."""
import os
import subprocess
import sys
import time

from design import HERE,read,save,sha


def main():
    parent=HERE/'runs'/'evaluation_20261123_3471634e'
    initial_exit=read(parent/'exit.json')
    assert initial_exit['complete'] is False and initial_exit['completed_applications']==[]
    assert not (parent/'complete.json').exists()
    qualification=read(HERE/'technical_qualification.json')
    frozen=read(HERE/'deployment_identity.json')
    assert qualification['passed'] and qualification['source_identity']==frozen
    assert all(sha(HERE/name)==digest for name,digest in frozen.items())
    first=parent/'xapian'
    assert read(first/'batch_summary.json')==dict(planned=36,completed=36,all_passed=True)
    assert read(first/'final_state_audit.json')['passed']
    assert read(first/'independent_raw_audit_v2.json')['passed']
    audit_hash=sha(HERE/'audit_posthoc_v2.py')
    save(parent/'continuation_start.json',dict(start_unix=time.time(),
        cause='Original audit reconstructed a report as available before its append; retained failure and all 36 Xapian runs.',
        original_exit_sha256=sha(parent/'exit.json'),audit_v2_sha256=audit_hash,
        frozen_source_identity=frozen,completed_before_continuation=36,
        applications_remaining=['moses','img-dnn']))
    completed=['xapian']
    try:
        for app in ['moses','img-dnn']:
            env=dict(os.environ,LIAS_APPLICATION=app)
            root=parent/app
            assert not root.exists()
            print('[Continue B/I/C evaluation] '+app,flush=True)
            subprocess.run([sys.executable,str(HERE/'run_batch.py'),'--phase','evaluation',
                            '--out',str(root),'--execute'],cwd=HERE,env=env,check=True)
            subprocess.run([sys.executable,str(HERE/'audit_posthoc_v2.py'),str(root),'--out',
                            str(root/'independent_raw_audit_v2.json')],cwd=HERE,env=env,check=True)
            completed.append(app)
            save(parent/'continuation_progress.json',dict(completed_applications=completed,
                completed_runs=sum(read(parent/name/'batch_summary.json')['completed'] for name in completed),planned=90))
        assert all(read(parent/app/'batch_summary.json')['all_passed'] and
                   read(parent/app/'independent_raw_audit_v2.json')['passed'] for app in completed)
        save(parent/'complete.json',dict(passed=True,applications=completed,planned=90,
            completed=90,completed_unix=time.time(),audit_v2_sha256=audit_hash,
            original_audit_interruption_retained=True))
        print('[B/I/C evaluation complete] 90/90; independent raw-data audits passed for three applications.',flush=True)
    finally:
        save(parent/'continuation_exit.json',dict(completed_applications=completed,
            completed_unix=time.time(),complete=(parent/'complete.json').exists()))


if __name__=='__main__':main()
