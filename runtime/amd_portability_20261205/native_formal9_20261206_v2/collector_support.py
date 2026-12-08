"""Application-thread readiness, independent usage gate, diagnostic telemetry."""
import json
import os
from pathlib import Path
import re
import time


def wait_target(supervisor,folder,executable):
    deadline=time.monotonic()+5
    previous=None;stable=0;observations=[]
    while time.monotonic()<deadline:
        assert supervisor.poll() is None,'App ended before counter attachment'
        try:
            pid=int((folder/'app.pid').read_text())
            actual=os.readlink('/proc/%s/exe'%pid)
            tids=sorted(int(p.name) for p in Path('/proc',str(pid),'task').iterdir())
            observations.append(dict(monotonic=time.monotonic(),pid=pid,tids=tids,executable=actual))
            if actual==str(executable) and len(tids)==10:
                stable=stable+1 if tids==previous else 1
                previous=tids
                if stable>=3:
                    (folder/'thread_ready.json').write_text(json.dumps(observations,indent=2)+'\n')
                    return pid,tids
        except (OSError,ValueError):pass
        time.sleep(.01)
    raise TimeoutError('No stable ten-thread app snapshot before perf')


def scope_usage(folder):
    usage=json.loads((folder/'cpu_usage.json').read_text())
    assert usage['exit_code']==0 and usage['cpu_seconds']>0
    totals={'cpu-clock':0.,'task-clock':0.};unavailable=[]
    for line in (folder/'perf.csv').read_text().splitlines():
        p=line.split(';')
        if len(p)<6 or p[3] not in totals:continue
        try:v=float(p[1])
        except ValueError:unavailable.append(line);continue
        totals[p[3]]+=v*{'msec':.001,'usec':1e-6,'nsec':1e-9}[p[2]]
    ratios={e:v/usage['cpu_seconds'] for e,v in totals.items()}
    return dict(passed=all(.9<=r<=1.1 for r in ratios.values()),usage=usage,
                perf_cpu_seconds=totals,ratios_to_rusage=ratios,unavailable_clock_rows=unavailable,
                qualification='Whole app CPU envelope, not a reconstruction of missed events')


def observe_cpu(pid,tids):
    rows=[]
    for tid in tids:
        try:
            base=Path('/proc',str(pid),'task',str(tid))
            stat=(base/'stat').read_text().rsplit(')',1)[1].split()
            sched=(base/'schedstat').read_text().split()
            status=(base/'status').read_text()
            migration=re.search(r'se\.nr_migrations\s*:\s*(\d+)',(base/'sched').read_text())
            rows.append(dict(tid=tid,utime_ticks=int(stat[11]),stime_ticks=int(stat[12]),
                             start_ticks=int(stat[19]),last_cpu=int(stat[36]),
                             running_ns=int(sched[0]),waiting_ns=int(sched[1]),
                             migration_count=int(migration[1]) if migration else None,
                             allowed_cpus=re.search(r'Cpus_allowed_list:\s*(\S+)',status)[1]))
        except (OSError,ProcessLookupError):pass
    wanted={40,41,44,45,46,47,88,89,92,93,94,95};cpus={}
    for line in Path('/proc/stat').read_text().splitlines():
        name,*values=line.split()
        if name.startswith('cpu') and name[3:].isdigit() and int(name[3:]) in wanted:
            cpus[name]=list(map(int,values))
    return dict(threads=rows,system_cpu_ticks=cpus)
