"""Owned pqos/proc acquisition for the explicitly adapted modern baselines.

No allocations, resets, package installation, workload launching or global kills.
Importing this module has no side effects. Missing telemetry is an error, not0.
"""
import json
import math
import os
import re
import signal
import subprocess
import threading
import time
from pathlib import Path
from process_lifecycle import ProcTelemetryError,CollectorExited,read_process_file

FEATURES=['CPU_Utilization','Frequency','IPC','Misses','MBL','Virt_Memory','Res_Memory',
          'Allocated_Cache','Allocated_Core','MBL_N','Allocated_Cache_N','Allocated_Core_N']
WORKLOAD_FEATURES=FEATURES[:9]

class TelemetryUnavailable(RuntimeError):
    """Collector has not produced fresh complete rows; never a synthetic zero."""


def proc_stat(text):
    # comm can contain spaces and parentheses; final ')' ends field2.
    fields=text[text.rindex(')')+2:].split()
    return dict(ticks=int(fields[11])+int(fields[12]),starttime=int(fields[19]),
                minor_faults=int(fields[7]),major_faults=int(fields[9]))


def proc_status(text):
    result={}
    for key in ('VmSize','VmRSS'):
        match=re.search(r'^'+key+r':\s+(\d+)\s+kB\s*$',text,re.M)
        if not match:raise ValueError('Missing /proc status '+key)
        result[key]=int(match[1])*1024
    return result


def cpu_frequencies(text):
    result={}
    for block in re.split(r'\n\s*\n',text):
        cpu=re.search(r'^processor\s*:\s*(\d+)',block,re.M)
        mhz=re.search(r'^cpu MHz\s*:\s*([\d.]+)',block,re.M)
        if cpu and mhz:result[int(cpu[1])]=float(mhz[1])
    return result


def numeric(text):
    match=re.fullmatch(r'([+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+\-]?\d+)?)([kKmMgG]?)',text)
    if not match:raise ValueError('Unsupported or unavailable pqos number: '+text)
    value=float(match[1])*{'':1,'k':1e3,'m':1e6,'g':1e9}[match[2].lower()]
    if not math.isfinite(value) or value<0:raise ValueError('Invalid pqos number')
    return value


class PqosParser:
    def __init__(self):self.header=None

    def feed(self,line):
        tokens=line.strip().split()
        if 'PID' in tokens and 'IPC' in tokens:
            self.header=tokens;return None
        if not tokens or self.header is None or not tokens[0].isdigit():return None
        if len(tokens)!=len(self.header):raise ValueError('pqos header/data length disagreement')
        columns=dict(zip(self.header,tokens))
        def field(prefix):
            keys=[k for k in columns if k==prefix or k.startswith(prefix+'[')]
            if len(keys)!=1:raise ValueError('Missing/ambiguous pqos '+prefix+' column')
            return columns[keys[0]]
        misses=next((columns[k] for k in columns if k in ('MISS','MISSES')),None)
        if misses is None:raise ValueError('pqos IPC/MISS monitoring unsupported')
        return dict(pid=int(field('PID')),IPC=numeric(field('IPC')),
                    Misses=numeric(misses)/1000.,MBL=numeric(field('MBL')))


class Telemetry:
    def __init__(self,app_pid,lc_cpus,neighbor_pids,out,origin,read_text=None,popen=None,
                 clock=None,runner=None,ticks_per_second=None):
        self.app_pid=int(app_pid);self.lc_cpus=list(map(int,lc_cpus))
        self.neighbor_pids=sorted(set(map(int,neighbor_pids)))
        if self.app_pid<=1 or self.app_pid in self.neighbor_pids:raise ValueError('Invalid monitored process set')
        self.out=Path(out);self.origin=origin
        self.read=read_text or (lambda p:Path(p).read_text())
        self.popen=popen or subprocess.Popen;self.run=runner or subprocess.run
        self.clock=clock or time.monotonic
        self.hz=ticks_per_second or os.sysconf('SC_CLK_TCK')
        self.process=None;self.segments=[];self.latest={};self.previous={};self.pid_starts={}
        self.parser=PqosParser();self.offset=0;self.partial='';self.error=None
        self.stop_event=threading.Event();self.thread=None;self.lock=threading.RLock()
        self.sequence=0;self.last_snapshot_rows=None

    def _proc(self,pid):
        stats=proc_stat(read_process_file(pid,'stat',self.read))
        if pid in self.pid_starts and self.pid_starts[pid]!=stats['starttime']:
            raise RuntimeError('Monitored PID was reused: '+str(pid))
        self.pid_starts[pid]=stats['starttime']
        status=read_process_file(pid,'status',self.read)
        try:memory=proc_status(status)
        except ValueError as exc:
            if str(exc).startswith('Missing /proc status '):
                raise ProcTelemetryError(pid,f'/proc/{pid}/status',exc,kind='incomplete') from exc
            raise
        return {**stats,**memory}

    def start(self):
        if self.process is not None:raise RuntimeError('Telemetry already started')
        self.out.mkdir(parents=True,exist_ok=True)
        self._start_segment()
        self.thread=threading.Thread(target=self._reader,daemon=True);self.thread.start()
        return self

    def _start_segment(self):
        pids=[self.app_pid]+self.neighbor_pids
        now=self.clock()
        for pid in pids:self.previous[pid]=(now,self._proc(pid))
        folder=self.out/f'pqos_{len(self.segments):03d}';folder.mkdir()
        self.folder=folder;self.raw=folder/'pqos.txt';self.launcher_pid=folder/'pqos.pid'
        self.handle=self.raw.open('w')
        self.pid_spec='all:'+','.join(map(str,pids))
        args=['sudo','-n','sh','-c','printf "%s\\n" "$$" > "$1"; shift; exec "$@"',
              'sh',str(self.launcher_pid),'stdbuf','-oL','pqos','--iface=os','-i','1','-p',self.pid_spec]
        self.process=self.popen(args,stdout=self.handle,stderr=subprocess.STDOUT)
        self.latest={};self.parser=PqosParser();self.offset=0;self.partial=''
        self.segments.append(dict(folder=folder.name,pids=pids,started_seconds=now-self.origin,
                                  command=args,interval_seconds=.1,stopped_seconds=None))
        self._save_segments()

    def _save_segments(self):
        (self.out/'telemetry_sessions.json').write_text(json.dumps(self.segments,indent=2)+'\n')

    def _ingest(self):
        with self.raw.open() as f:
            f.seek(self.offset);new=f.read();self.offset=f.tell()
        self.partial+=new
        while '\n' in self.partial:
            line,self.partial=self.partial.split('\n',1)
            row=self.parser.feed(line)
            if row:
                if row['pid'] not in [self.app_pid]+self.neighbor_pids:
                    raise ValueError('Unexpected PID in pqos output')
                row['observed_seconds']=self.clock()-self.origin
                row['row_id']=self.sequence;self.sequence+=1
                self.latest[row['pid']]=row
                with (self.out/'pqos_rows.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')

    def _reader(self):
        try:
            while not self.stop_event.wait(.02):
                with self.lock:
                    self._ingest()
                    code=self.process.poll()
                    if code is not None:raise CollectorExited(code)
        except Exception as exc:self.error=exc

    def update_neighbors(self,pids):
        pids=sorted(set(map(int,pids)))
        if pids==self.neighbor_pids:return False
        if self.app_pid in pids or any(p<=1 for p in pids):raise ValueError('Invalid neighbor PID set')
        with self.lock:
            self._stop_segment()
            self.neighbor_pids=pids;self._start_segment()
        return True

    def snapshot(self,cores,ways,neighbor_cores,neighbor_ways,mb_per_way):
        with self.lock:
            if self.error:raise self.error
            self._ingest();now=self.clock()
            if mb_per_way<=0 or cores<=0 or ways<=0:raise ValueError('Actual allocation/LLC geometry required')
            frequencies=cpu_frequencies(self.read('/proc/cpuinfo'))
            def workload(pids,cpus,ncores,nways):
                rows=[];cpu=vm=rss=0.
                for pid in pids:
                    row=self.latest.get(pid)
                    if row is None or now-self.origin-row['observed_seconds']>1.5:
                        raise TelemetryUnavailable('Fresh real pqos row unavailable for PID '+str(pid))
                    current=self._proc(pid);previous_at,previous=self.previous[pid]
                    dt=now-previous_at;delta=current['ticks']-previous['ticks']
                    if dt<=0 or delta<0:raise ValueError('Invalid process CPU interval')
                    cpu+=100.*delta/self.hz/dt;vm+=current['VmSize'];rss+=current['VmRSS']
                    self.previous[pid]=(now,current);rows.append(row)
                if not cpus or any(c not in frequencies for c in cpus):raise RuntimeError('Assigned CPU MHz missing')
                return dict(CPU_Utilization=cpu,Frequency=sum(frequencies[c] for c in cpus)/len(cpus),
                    IPC=sum(r['IPC'] for r in rows)/len(rows),Misses=sum(r['Misses'] for r in rows),
                    MBL=sum(r['MBL'] for r in rows),Virt_Memory=vm,Res_Memory=rss,
                    Allocated_Cache=nways*mb_per_way,Allocated_Core=ncores)
            lc=workload([self.app_pid],list(range(cores)),cores,ways)
            jobs=[lc];names=['LC'];neighbor=None
            if self.neighbor_pids:
                # Caller gives physical pressure cores, not its fictitious remaining share.
                cpus=sorted({int(c) for pid in self.neighbor_pids for c in
                    parse_cpu_list(next(line.split(':',1)[1].strip() for line in
                    read_process_file(pid,'status',self.read).splitlines() if line.startswith('Cpus_allowed_list:')))})
                neighbor=workload(self.neighbor_pids,cpus,neighbor_cores,neighbor_ways)
                jobs.append(neighbor);names.append('BE')
            features={**lc,'MBL_N':neighbor['MBL'] if neighbor else 0.,
                      'Allocated_Cache_N':neighbor_ways*mb_per_way if neighbor else 0.,
                      'Allocated_Core_N':neighbor_cores if neighbor else 0.}
            result=dict(observed_seconds=now-self.origin,features=features,active_jobs=names,
                sample_id='telemetry_'+str(self.latest[self.app_pid]['row_id']),
                orchid_workloads=jobs,
                workload_feature_order=WORKLOAD_FEATURES,lc_ipc=lc['IPC'],
                be_ipc=neighbor['IPC'] if neighbor else None,
                pqos_rows={str(p):dict(self.latest[p]) for p in [self.app_pid]+self.neighbor_pids})
            with (self.out/'snapshots.jsonl').open('a') as f:f.write(json.dumps(result)+'\n')
            return result

    def _stop_segment(self):
        if self.process is None:return
        if self.process.poll() is None:
            pid=int(self.launcher_pid.read_text().strip())
            try:args=read_process_file(pid,'cmdline',self.read).split('\0')
            except ProcTelemetryError:
                # Collector cleanup is complete only after the owned launcher is
                # actually reaped; an absent proc entry alone is not success.
                self.process.wait(timeout=1);args=None
            if args is not None:
                if not any(Path(a).name=='pqos' for a in args) or self.pid_spec not in args:
                    try:self.process.wait(timeout=1)
                    except subprocess.TimeoutExpired:raise RuntimeError('Refuse to signal unowned pqos PID')
                else:
                    for sig in ['INT','TERM','KILL']:
                        try:self.run(['sudo','-n','kill','-'+sig,str(pid)],check=True,capture_output=True,timeout=5)
                        except (ProcessLookupError,subprocess.CalledProcessError):
                            # Reap a just-exited collector; otherwise propagate the
                            # signal failure (including permissions), never retry
                            # against a different PID or kill by process name.
                            self.process.wait(timeout=1)
                            break
                        try:self.process.wait(timeout=3);break
                        except subprocess.TimeoutExpired:continue
                    if self.process.poll() is None:raise RuntimeError('Owned pqos failed to stop')
        self._ingest();self.handle.close()
        self.segments[-1]['stopped_seconds']=self.clock()-self.origin
        self.segments[-1]['returncode']=self.process.poll();self._save_segments()
        self.process=None

    def stop(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=3)
        if self.thread and self.thread.is_alive():raise RuntimeError('Telemetry reader did not stop')
        with self.lock:self._stop_segment()


def parse_cpu_list(text):
    result=[]
    for span in text.split(','):
        ends=list(map(int,span.split('-')))
        result.extend(range(ends[0],ends[-1]+1))
    return result
