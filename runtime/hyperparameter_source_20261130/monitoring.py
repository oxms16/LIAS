"""Independent resource evidence; never feeds EIE/IIE detectors."""
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from support import command, save
from runtime import Session
from common import PerfFrames

class IMC(Session):
    def __init__(self,out,start,p):
        self.events=[f'{d.name}/{name}/' for d in sorted(Path('/sys/bus/event_source/devices').glob('uncore_imc_*'))
                     for name in ['cas_count_read','cas_count_write']]
        if not self.events: raise RuntimeError('Socket IMC telemetry unavailable;do not silently omit')
        self.out=out/'imc_000'; self.out.mkdir()
        self.kind,self.index,self.start,self.p='imc',0,start,p
        self.interval_ms=1000
        self.log=(self.out/'launcher.log').open('w')
        self.started=time.monotonic(); self.stop_requested=self.ended=None
        self.process=subprocess.Popen(['sudo','-n','sh','-c','printf "%s\\n" "$$" > "$1"; shift; exec "$@"',
            'sh',str(self.out/'perf.pid'),'perf','stat','-C','0','-I','1000','-x',';','-e',','.join(self.events),
            '-o',str(self.out/'events.txt')],stdout=self.log,stderr=subprocess.STDOUT)
        self.reader=PerfFrames(self.out/'events.txt',self.events,90.)
        save(self.out/'units.json',{'cpu':0,'package':'socket0','rate_unit':'MiB/s',
            'events':{e:{'scale':(Path('/sys/bus/event_source/devices')/e.split('/')[0]/'events'/(e.split('/')[1]+'.scale')).read_text().strip(),
                         'unit':(Path('/sys/bus/event_source/devices')/e.split('/')[0]/'events'/(e.split('/')[1]+'.unit')).read_text().strip()} for e in self.events},
            'scope':'perf already applies scale;sum channel rates,do not multiply by64again'})

class Sampler:
    def __init__(self,pid,injection,start,out):
        self.pid,self.injection,self.start,self.out=pid,injection,start,out
        self.rows=[]; self.error=None; self.stop_event=threading.Event()
        self.thread=threading.Thread(target=self.run,name='independent-resource-evidence',daemon=True)

    def tasks(self,pids):
        result=[]
        for pid in pids:
            for task in Path(f'/proc/{pid}/task').glob('*'):
                try:
                    status=(task/'status').read_text(); stat=(task/'stat').read_text().rsplit(')',1)[1].split()
                    sched=list(map(int,(task/'schedstat').read_text().split()))
                    result.append({'pid':pid,'tid':int(task.name),'cpu_ticks':int(stat[11])+int(stat[12]),
                        'start_ticks':int(stat[19]),'running_ns':sched[0],'waiting_ns':sched[1],
                        'allowed_cpus':re.search(r'Cpus_allowed_list:\s*(\S+)',status)[1]})
                except (FileNotFoundError,ProcessLookupError): continue
        return result

    def run(self):
        try:
            with (self.out/'resource_samples.jsonl').open('w') as stream:
                while not self.stop_event.is_set():
                    workers=self.injection.pids() if self.injection.active else []
                    row={'observed_seconds':time.monotonic()-self.start,'LC':self.tasks([self.pid]),
                         'pressure':self.tasks(workers),'ticks_per_second':os.sysconf('SC_CLK_TCK')}
                    self.rows.append(row); stream.write(__import__('json').dumps(row)+'\n');stream.flush()
                    self.stop_event.wait(2.)
        except BaseException as e: self.error=type(e).__name__+': '+str(e)

    def stop(self):
        self.stop_event.set();self.thread.join(timeout=15)
        if self.thread.is_alive():raise RuntimeError('Evidence sampler did not stop')
        if self.error:raise RuntimeError('Evidence sampler: '+self.error)

def task_deltas(samples,kind,begin,end):
    selected=[r for r in samples if begin<=r['observed_seconds']<=end]
    if len(selected)<2:return None
    first,last={},{}
    for r in selected:
        for t in r[kind]:
            key=(t['pid'],t['tid'],t['start_ticks'])
            first.setdefault(key,t);last[key]=t
    seconds=selected[-1]['observed_seconds']-selected[0]['observed_seconds']
    hz=selected[0]['ticks_per_second']
    return {'sample_seconds':seconds,'cpu_seconds':sum(last[k]['cpu_ticks']-v['cpu_ticks'] for k,v in first.items())/hz,
            'sched_wait_seconds':sum(last[k]['waiting_ns']-v['waiting_ns'] for k,v in first.items())/1e9,
            'allowed_cpus':sorted({t['allowed_cpus'] for r in selected for t in r[kind]})}

def evidence(reports,imc_rows,worker_rows,samples,at):
    import numpy as np
    def window(rows,begin,end):
        return [r for r in rows if r['valid'] and r['begin_seconds']>=begin and r['end_seconds']<=end]
    def report_stats(begin,end):
        values=[r['p99_ms'] for r in reports if begin<=r['observed_seconds']<=end]
        return {'reports':len(values),'median_P99_ms':float(np.median(values)) if values else None,
                'p95_period_P99_ms':float(np.quantile(values,.95)) if values else None}
    before=report_stats(at-30,at-2);after=report_stats(at+2,at+30)
    memory=[]
    for begin,end in [(at-30,at-2),(at+2,at+30)]:
        rows=window(imc_rows,begin,end)
        memory.append(float(np.mean([sum(r['rates'].values()) for r in rows])) if rows else None)
    worker=window(worker_rows,at+2,at+30)
    task=task_deltas(samples,'pressure',at+2,at+30)
    return {'at_seconds':at,'LC_before':before,'LC_after':after,
        'LC_median_ratio':after['median_P99_ms']/before['median_P99_ms'] if before['median_P99_ms'] else None,
        'LC_p95_ratio':after['p95_period_P99_ms']/before['p95_period_P99_ms'] if before['p95_period_P99_ms'] else None,
        'IMC_before_MiB_per_second':memory[0],'IMC_after_MiB_per_second':memory[1],
        'worker_cache_misses_per_second':float(np.mean([r['rates']['cache-misses'] for r in worker])) if worker else None,
        'pressure_tasks':task,
        'LC_before_tasks':task_deltas(samples,'LC',at-30,at-2),
        'LC_after_tasks':task_deltas(samples,'LC',at+2,at+30),
        'scope':'Independent diagnostics,not a main-run exclusion rule;before/after mixed-event context is retained.'}
