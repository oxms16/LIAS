"""Queue behind the active 126-run batch, then calibrate and run the supplement."""
import fcntl
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from calibration import freeze
from design import HERE,all_plans

PREDECESSOR=Path('/home/zhaoanbang/lias_revision/retest126_counteronly_20261207_v3/runs/formal126_resume_20261207_v1')
LEASE=Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock')


def save(name,value):
    path=HERE/name;tmp=path.with_suffix('.writing');tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.replace(path)


def paused_checkpoint():
    state=json.loads((PREDECESSOR/'status.json').read_text())
    if state.get('state')!='paused_by_user':return None
    if not (state.get('resource_restoration_passed') and state.get('global_lock_released') and state.get('pmu_restored')==4):
        raise RuntimeError('Paused predecessor restoration is not qualified')
    if state.get('completed_count')!=len(state.get('completed_cases',{})) or state['completed_count']+state['remaining_count']!=126:
        raise RuntimeError('Paused predecessor inventory is incomplete')
    if not state.get('next_case') or state['next_case'] in state['completed_cases']:
        raise RuntimeError('Invalid predecessor resume checkpoint')
    return dict(predecessor_status_sha256=hashlib.sha256((PREDECESSOR/'status.json').read_bytes()).hexdigest(),
        completed_count=state['completed_count'],remaining_count=state['remaining_count'],next_case=state['next_case'],
        predecessor=str(PREDECESSOR),restoration_passed=True,
        authorization='User explicitly requested prioritizing the three-LC supplement by pausing the current experiment')


def wait_predecessor(allow_paused=False):
    deadline=time.monotonic()+24*3600
    while True:
        if allow_paused:
            receipt=paused_checkpoint()
            if receipt is not None:
                save('priority_pause_handoff.json',receipt);return
        if (PREDECESSOR/'completion.json').exists():
            complete=json.loads((PREDECESSOR/'completion.json').read_text())
            state=json.loads((PREDECESSOR/'status.json').read_text())
            if complete.get('passed') and complete.get('total')==126 and state['state']=='complete':return
        state=json.loads((PREDECESSOR/'status.json').read_text())
        if state['state']=='failed':raise RuntimeError('Predecessor failed; do not touch its resources')
        if time.monotonic()>deadline:raise TimeoutError('24-hour queue limit reached')
        save('status.json',dict(state='queued',reason='Waiting for active 126-run batch to complete',
            predecessor=str(PREDECESSOR),predecessor_completed=state.get('completed_count'),queued_unix=time.time()))
        time.sleep(30)


def child(argv,lease=None,timeout=600):
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    descriptors=()
    if lease is not None:
        env['LIAS_EXPERIMENT_LEASE_FD']=str(lease.fileno());descriptors=(lease.fileno(),)
    process=subprocess.Popen([sys.executable,*argv],cwd=HERE,env=env,pass_fds=descriptors)
    try:
        if process.wait(timeout=timeout):raise RuntimeError('Child failed: '+str(argv))
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            try:process.wait(timeout=90)
            except subprocess.TimeoutExpired:
                process.kill();process.wait();raise RuntimeError('Child exceeded restoration grace period')


def run_case(name,lease,done):
    path=HERE/'runs'/name
    if path.exists():raise RuntimeError('Existing attempt is retained; no automatic retry: '+name)
    save('status.json',dict(state='running',active=name,completed=done))
    print('START',name,flush=True)
    child(['run.py','plans/'+name+'.json','--execute','--out',str(path)],lease,timeout=750)
    child(['audit.py',str(path)],timeout=120)
    child(['independent_formula_audit.py',str(path)],timeout=120)
    if not name.startswith('profile_'):child(['analyze.py',str(path)],timeout=120)
    done.append(name);save('status.json',dict(state='running',active=None,completed=done))
    print('COMPLETE',name,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--allow-user-paused',action='store_true');args=parser.parse_args()
    def stop(signum,frame):raise KeyboardInterrupt(signum)
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    done=[]
    with (HERE/'queue.lock').open('a') as queue:
        fcntl.flock(queue,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (HERE/'queued.json').exists():raise RuntimeError('Already dispatched')
        save('queued.json',dict(pid=os.getpid(),queued_unix=time.time(),predecessor=str(PREDECESSOR),
            resource_choice='User confirmed 3 independent cores and 6 LLC ways per LC; new tau calibration',
            evaluations=1,calibration_profiles=12,technical_checks=1))
        try:
            wait_predecessor(args.allow_user_paused)
            with LEASE.open('a') as lease:
                # Blocking lease is only acquired after the previous full pipeline completed.
                fcntl.flock(lease,fcntl.LOCK_EX)
                if (HERE/'priority_pause_handoff.json').exists():
                    expected=json.loads((HERE/'priority_pause_handoff.json').read_text())
                    if paused_checkpoint()!=expected:raise RuntimeError('Predecessor pause checkpoint changed before acquisition')
                    if Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()!='4':
                        raise RuntimeError('Predecessor PMU was not restored')
                save('started.json',dict(start_unix=time.time(),pid=os.getpid()))
                child(['-m','unittest','discover','-s','.','-p','test_*.py','-v'],timeout=120)
                for name in all_plans():
                    if name.startswith('profile_'):run_case(name,lease,done)
                registry=freeze([HERE/'runs'/name for name in done])
                save('calibration_complete.json',dict(passed=True,applications=registry['applications']))
                run_case('technical_three_lc_normal',lease,done)
                save('technical_qualification.json',dict(passed=True,calibration_registry='calibration/registry.json',
                    normal_check='runs/technical_three_lc_normal/audit.json'))
                run_case('three_lc_qps_up_down',lease,done)
            save('complete.json',dict(passed=True,end_unix=time.time(),completed=done))
            save('status.json',dict(state='complete',active=None,completed=done))
        except BaseException as e:
            save('failure.json',dict(error=repr(e),completed=done,time_unix=time.time()))
            save('status.json',dict(state='failed',error=repr(e),completed=done));raise
