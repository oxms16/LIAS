"""Stop only this run's perf; an already-exited target is a successful no-op."""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def signal_owned_perf(pid_file, events_file, signum, proc_root=Path('/proc'), send=os.kill):
    pid=int(Path(pid_file).read_text().strip())
    if pid <= 1: raise ValueError('Invalid collector PID')
    proc=proc_root/str(pid)
    try:
        status=(proc/'status').read_text()
        if any(line.startswith('State:') and line.split()[1]=='Z' for line in status.splitlines()):
            return {'pid':pid,'state':'already_exited_zombie'}
        comm=(proc/'comm').read_text().strip()
        args=(proc/'cmdline').read_bytes().split(b'\0')
    except (FileNotFoundError,ProcessLookupError):
        return {'pid':pid,'state':'already_exited'}
    if comm!='perf' or os.fsencode(str(events_file)) not in args:
        try:
            again=(proc/'status').read_text()
            if any(line.startswith('State:') and line.split()[1]=='Z' for line in again.splitlines()):
                return {'pid':pid,'state':'exited_during_identity_check'}
        except (FileNotFoundError,ProcessLookupError):
            return {'pid':pid,'state':'exited_during_identity_check'}
        raise RuntimeError('Refuse to signal a process not owned by this collector')
    try:
        send(pid,signum)
    except ProcessLookupError:
        return {'pid':pid,'state':'exited_between_check_and_signal'}
    # Permission errors and unexpected failures are deliberately not swallowed.
    return {'pid':pid,'state':'signal_sent','signal':int(signum)}


def record(out,value):
    with (out/'perf_lifecycle.jsonl').open('a') as handle:
        handle.write(json.dumps({'monotonic_seconds':time.monotonic(),**value})+'\n')


def stop_perf(process,out):
    if process is None: return
    code=process.poll()
    if code is not None:
        record(out,{'state':'launcher_already_exited','returncode':code}); return
    for name in ['INT','TERM','KILL']:
        command=['sudo','-n',sys.executable,str(Path(__file__).resolve()),'--pid-file',str(out/'perf.pid'),
                 '--events-file',str(out/'events.txt'),'--signal',name]
        result=subprocess.run(command,check=True,text=True,capture_output=True,timeout=10)
        record(out,json.loads(result.stdout))
        try:
            code=process.wait(timeout=5)
            record(out,{'state':'launcher_reaped','returncode':code}); return
        except subprocess.TimeoutExpired: continue
    raise RuntimeError('Owned collector did not terminate')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--pid-file',type=Path,required=True)
    parser.add_argument('--events-file',type=Path,required=True);parser.add_argument('--signal',choices=['INT','TERM','KILL'],required=True)
    args=parser.parse_args()
    print(json.dumps(signal_owned_perf(args.pid_file,args.events_file,getattr(signal,'SIG'+args.signal))))
