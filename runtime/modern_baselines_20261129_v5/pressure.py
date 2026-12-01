"""Owned fixed-placement CPU/cache/memory injection with reversible PID COS3."""
import re
import json
import subprocess
import time
import threading
from functools import wraps
from common import command, inspect, save
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf

# Exact frozen image supplied by qualified B/I/C protocol, not a mutable tag.
IMAGE = 'sha256:49ff579f8e5640018a246f2066cacbbf07a6a4389ee4e63bf4bb33cc3ef806f4'


def locked(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return call

class IPCSession:
    """One real worker, non-inherited counters; never counts supervisor plus child."""
    def __init__(self,out,kind,pid,origin):
        self.out=out/('pressure_ipc_'+kind+'_'+str(pid));self.out.mkdir()
        self.kind,self.pid,self.origin=kind,pid,origin
        self.started=time.monotonic();self.stopped=False;self.stopped_seconds=None
        self.log=(self.out/'launcher.log').open('w')
        self.process=subprocess.Popen(['sudo','-n','sh','-c',
            'printf "%s\\n" "$$" > "$1"; shift; exec "$@"','sh',str(self.out/'perf.pid'),
            'perf','stat','--no-inherit','-I','1000','-x',';','-e','cycles,instructions',
            '-p',str(pid),'-o',str(self.out/'events.txt')],stdout=self.log,stderr=subprocess.STDOUT)
        self.reader=PerfFrames(self.out/'events.txt',['cycles','instructions'],10.)
        save(self.out/'identity.json',{'pressure':kind,'worker_pid':pid,'inherit':False,
             'origin_monotonic':origin,'started_monotonic':self.started,
             'started_seconds':self.started-origin,'interval_ms':1000})

    def poll(self):
        rows=self.reader.poll()
        for row in rows:
            row.update(pressure=self.kind,worker_pid=self.pid,
                end_seconds=self.started-self.origin+row['perf_seconds'])
            row['begin_seconds']=row['end_seconds']-row['interval_seconds']
            row['full_interval']=.8<=row['interval_seconds']<=1.5
            row['valid']=row['valid'] and row['full_interval']
        if rows:
            with (self.out.parent/'pressure_ipc_frames.jsonl').open('a') as f:
                for row in rows:f.write(json.dumps(row)+'\n')
        return rows

    def stop(self):
        if self.stopped:return
        stop_perf(self.process,self.out)
        self.stopped=True;self.log.close();self.poll()
        self.stopped_seconds=time.monotonic()-self.origin
        save(self.out/'stopped.json',{'stopped_seconds':self.stopped_seconds,
             'returncode':self.process.poll()})


class Pressure:
    def __init__(self, owner, out, origin):
        self.owner, self.out, self.origin = owner, out, origin
        self.names, self.active = {}, set()
        self.original = None
        self.planned_stop = False
        self.last_check = 0.
        self.ipc=[]
        self.ipc_errors=[]
        self.lock=threading.RLock()

    def save_sessions(self):
        save(self.out/'pressure_perf_sessions.json',[
             {'kind':s.kind,'pid':s.pid,'folder':s.out.name,'started_seconds':s.started-s.origin,
              'interval_ms':1000,'events':['cycles','instructions'],'stopped_seconds':s.stopped_seconds,
              'inherit':False,'returncode':s.process.poll()} for s in self.ipc])

    def stop_ipc(self,kind=None):
        errors=[]
        for session in self.ipc:
            if kind is None or session.kind==kind:
                try:session.stop()
                except Exception as exc:errors.append(repr(exc))
        self.ipc_errors.extend(errors)
        self.save_sessions()
        if errors:raise RuntimeError('Owned pressure IPC cleanup: '+str(errors))

    def prepare(self, unused=None):
        self.original = command(['sudo','-n','pqos','--iface=os','-s'])
        first = self.original.split('L3CA COS definitions for Socket 1:')[0]
        self.mask = re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)', first)[1]
        for kind, cpus, args in [('cpu','0-2',['--cpu','3','--cpu-method','int64','--cpu-load','100']),
                                  ('cache','6-9',['--cache','1','--cache-size','16M']),
                                  ('memory','6-9',['--vm','2','--vm-bytes','512M','--vm-keep','--vm-method','write64'])]:
            name = 'lias-ext-'+self.owner[:12]+'-'+kind
            command(['docker','create','--pull','never','--name',name,'--label','lias.external='+self.owner,
                     '--network','none','--cpuset-cpus='+cpus,'--cpuset-mems=0','--memory=2g','--memory-swap=2g',
                     '--pids-limit=64',IMAGE,*args,'--no-rand-seed','--timeout','1200s','--metrics-brief'])
            self.names[kind] = name

    @locked
    def start(self, kind):
        name = self.names[kind]
        command(['docker','start',name]); self.active.add(kind)
        deadline = time.monotonic()+8
        stable_workers=None;stable_since=None
        while time.monotonic()<deadline:
            state=inspect(name)['State']
            if not state['Running'] or state['OOMKilled']: raise RuntimeError('Pressure startup failed')
            top=command(['docker','top',name,'-eo','pid,ppid,comm'])
            marker='stress-ng-vm' if kind=='memory' else 'stress-ng-'+kind
            processes=[line.split() for line in top.splitlines()[1:]]
            parent_pids={line[1] for line in processes}
            workers=[line[0] for line in processes if marker in line[2] and line[0] not in parent_pids]
            if len(workers)=={'cpu':3,'cache':1,'memory':2}[kind]:
                if stable_workers!=workers:
                    stable_workers=workers;stable_since=time.monotonic()
                if time.monotonic()-stable_since<.3:
                    time.sleep(.05);continue
                if kind=='cache':
                    pids=[line.split()[0] for line in top.splitlines()[1:]]
                    command(['sudo','-n','pqos','--iface=os','-e','llc@0:3=0xff000'])
                    command(['sudo','-n','pqos','--iface=os','-a','pid:3='+','.join(pids)])
                elif kind=='memory':
                    # Explicit PID association avoids recycled cache PIDs retaining
                    # COS3; COS2's complementary mask follows the common executor.
                    pids=[line.split()[0] for line in top.splitlines()[1:]]
                    command(['sudo','-n','pqos','--iface=os','-a','pid:2='+','.join(pids)])
                save(self.out/('pressure_'+kind+'_ready.json'),{'top':top,'inspect':state,
                     'worker_leaf_pids':workers,'ready_seconds':time.monotonic()-self.origin,
                     'CAT':command(['sudo','-n','pqos','--iface=os','-s'])})
                for pid in workers:
                    self.ipc.append(IPCSession(self.out,kind,int(pid),self.origin))
                self.save_sessions()
                return
            time.sleep(.05)
        raise TimeoutError('No observed pressure worker')

    @locked
    def stop(self, kind):
        name=self.names[kind]
        if kind not in self.active: raise RuntimeError('Pressure not active')
        self.check(force=True)
        save(self.out/('pressure_'+kind+'_before_stop.json'),inspect(name))
        self.stop_ipc(kind)
        command(['docker','stop','--time','5',name],timeout=15)
        save(self.out/('pressure_'+kind+'_after_stop.json'),inspect(name))
        self.active.remove(kind)

    @locked
    def check(self, force=False):
        if not force and time.monotonic()-self.last_check < 2:
            return
        self.last_check = time.monotonic()
        for kind in self.active:
            state=inspect(self.names[kind])['State']
            if not state['Running'] or state['OOMKilled']: raise RuntimeError('Pressure died early')
            marker='stress-ng-vm' if kind=='memory' else 'stress-ng-'+kind
            top=command(['docker','top',self.names[kind],'-eo','pid,ppid,comm'])
            processes=[line.split() for line in top.splitlines()[1:]]
            parents={line[1] for line in processes}
            leaves={int(line[0]) for line in processes if marker in line[2] and line[0] not in parents}
            attached={s.pid for s in self.ipc if s.kind==kind and not s.stopped}
            if leaves!=attached:raise RuntimeError('Pressure worker PID set changed; IPC coverage incomplete')
        for session in self.ipc:
            if session.stopped:continue
            session.poll()
            if session.process.poll() is not None:
                raise RuntimeError('Pressure IPC collector exited before planned stop')

    @locked
    def capture_and_remove(self):
        # Always remove owned stress containers even if a collector stop fails.
        ipc_failure=None
        try:self.stop_ipc()
        except Exception as exc:ipc_failure=repr(exc)
        for kind,name in self.names.items():
            info=inspect(name)
            if info['Config']['Labels'].get('lias.external')!=self.owner: raise RuntimeError('Pressure owner mismatch')
            if info['State']['Running']: command(['docker','stop','--time','5',name],timeout=15)
            logs=subprocess.run(['docker','logs',name],check=True,capture_output=True,text=True)
            (self.out/('pressure_'+kind+'.log')).write_text(logs.stdout+logs.stderr)
            save(self.out/('pressure_'+kind+'_final.json'),inspect(name))
            command(['docker','rm',name])
        if self.original is not None:
            command(['sudo','-n','pqos','--iface=os','-e','llc@0:3='+self.mask])
            cat=command(['sudo','-n','pqos','--iface=os','-s'])
            first=cat.split('L3CA COS definitions for Socket 1:')[0]
            assert int(re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)',first)[1],16)==int(self.mask,16)
        assert not command(['docker','ps','-aq','--filter','label=lias.external='+self.owner]).strip()
        save(self.out/'pressure_ipc_collection.json',{'workers':[
            {'kind':s.kind,'pid':s.pid,'folder':s.out.name,'started_seconds':s.started-s.origin,
             'stopped':s.stopped,'returncode':s.process.poll()} for s in self.ipc],
             'errors':self.ipc_errors,'aggregation':'per-worker instructions/cycles,never ratio of aggregate counts',
             'inherit':False})
        if ipc_failure:raise RuntimeError(ipc_failure)
