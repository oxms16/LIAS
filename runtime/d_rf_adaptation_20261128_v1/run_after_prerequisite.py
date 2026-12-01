"""Finite dependency queue: never compete with or signal the active Login B job."""
import argparse
import json
import subprocess
import sys
from datetime import datetime,timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent


def read(p):return json.loads(Path(p).read_text())
def state(phase,status='running',**extra):
    p=HERE/'queue_status.json';tmp=p.with_suffix('.writing')
    tmp.write_text(json.dumps({'phase':phase,'state':status,'inspection_seconds':3600,
        'observed_utc':datetime.now(timezone.utc).isoformat(),**extra},indent=2)+'\n');tmp.replace(p)


def run(prerequisite,pid):
    try:
        marker=prerequisite/'completion.json'
        finished_already=(marker.exists() and read(marker).get('passed')
                          and read(prerequisite/'status.json')['state']=='complete')
        proc=Path('/proc')/str(pid)
        if not finished_already and proc.exists():
            current=read(prerequisite/'status.json')
            assert current['state'] in ('running','complete'),'Prerequisite needs attention; do not take over'
            args=(proc/'cmdline').read_bytes().split(b'\0')
            assert b'run_login_B.py' in args and (proc/'cwd').resolve()==prerequisite.parents[1]
            state('waiting_for_Login_B9',prerequisite=str(prerequisite),prerequisite_pid=pid,
                prerequisite_process_start_ticks=(proc/'stat').read_text().rsplit(')',1)[1].split()[19])
            waiter=subprocess.Popen(['tail','--pid='+str(pid),'--sleep-interval=2','-f','/dev/null'],
                stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                for hour in range(3):
                    try:
                        code=waiter.wait(timeout=3600);assert code==0;break
                    except subprocess.TimeoutExpired:
                        state('waiting_for_Login_B9',prerequisite=str(prerequisite),prerequisite_pid=pid,
                              completed_hourly_checks=hour+1)
                else:raise TimeoutError('Prerequisite wait exceeded three hours; no D hardware started')
            finally:
                if waiter.poll() is None:waiter.terminate();waiter.wait(timeout=10)
        assert read(prerequisite/'status.json')['state']=='complete'
        finished=read(marker);assert finished['passed'] and finished['formal']==9
        sys.path.insert(0,str(HERE/'candidate_source'))
        from run import idle
        idle()
        assert Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()=='4'
        def command(label,args):
            with (HERE/(label+'.log')).open('w') as log:
                child=subprocess.Popen([sys.executable,*map(str,args)],cwd=HERE,stdout=log,stderr=subprocess.STDOUT)
                try:
                    while True:
                        state(label,pid=child.pid,prerequisite=str(prerequisite))
                        try:code=child.wait(timeout=3600);break
                        except subprocess.TimeoutExpired:continue
                except BaseException:
                    if child.poll() is None:
                        import signal
                        child.send_signal(signal.SIGINT);child.wait()
                    raise
            if code:raise RuntimeError(label+' failed; preserve logs and do not change the experiment definition')
        command('native_model_preparation',[HERE/'prepare_native_models.py'])
        root=HERE/'runs/Fresh_D36_20261128'
        command('fresh_D48',[HERE/'start_fresh_D.py','--out',root])
        assert read(root/'status.json')['state']=='complete'
        state('adapted_D36_complete','complete',formal_runs=36,technical_runs=12,
            result=str(root/'fresh_paired_RF_results.json'))
    except BaseException as exc:
        state('needs_attention','needs_attention',failure=repr(exc));raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prerequisite',type=Path,required=True);p.add_argument('--prerequisite-pid',type=int,required=True)
    a=p.parse_args();run(a.prerequisite.resolve(),a.prerequisite_pid)
