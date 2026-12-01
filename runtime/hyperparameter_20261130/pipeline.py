"""Run the authorized learning batch in tmux; stop on any stage/audit failure."""
import argparse
from datetime import datetime, timezone
import subprocess
import sys
from pathlib import Path
from protocol import HERE, read, write, sha

def run(plan,runtime,root):
    root=root.resolve();root.mkdir(parents=True,exist_ok=False)
    state=dict(status='starting',stage=None,started_utc=datetime.now(timezone.utc).isoformat(),
               plan_sha256=sha(plan),python=sys.executable,hardware_started=False)
    def update(**fields):
        state.update(fields);write(root/'pipeline_status.json',state)
    try:
        for stage in ['calibration','technical','evaluation']:
            dest=root/stage
            cmd=[sys.executable,'-u',str(HERE/'hardware.py'),'--plan',str(plan.resolve()),
                 '--runtime',str(runtime.resolve()),'--out',str(dest),'--stage',stage,'--execute']
            if stage!='calibration':cmd+=['--calibration',str(root/'calibration')]
            if stage=='evaluation':cmd+=['--qualification',str(root/'technical')]
            update(status='running',stage=stage,hardware_started=True)
            print(f'PIPELINE START {stage}',flush=True)
            with (root/(stage+'.console.log')).open('w',encoding='utf-8') as log:
                process=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1)
                for line in process.stdout:
                    print(line,end='',flush=True);log.write(line);log.flush()
                rc=process.wait()
            if rc:raise RuntimeError(f'{stage} exited {rc}; retained results at {dest}')
            if not read(dest/'batch_summary.json')['passed'] or not read(dest/'final_state_audit.json')['passed']:
                raise RuntimeError(f'{stage} failed qualification/restoration audit')
            print(f'PIPELINE PASSED {stage}',flush=True)
        update(stage='analysis')
        subprocess.run([sys.executable,str(HERE/'summarize.py'),'--runs',str(root/'evaluation'),
                        '--out',str(root/'analysis')],check=True)
        update(status='complete',stage='complete',finished_utc=datetime.now(timezone.utc).isoformat())
        print(f'PIPELINE SUCCESS {root}',flush=True)
    except BaseException as exc:
        update(status='failed',error=f'{type(exc).__name__}: {exc}',finished_utc=datetime.now(timezone.utc).isoformat())
        print(f'PIPELINE FAILED {exc}',flush=True)
        raise

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--runtime',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.plan,a.runtime,a.out)
