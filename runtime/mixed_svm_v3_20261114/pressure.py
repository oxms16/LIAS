"""Owned pressure on/off and independent multi-step atomic-QPS input driver."""
import subprocess
import time
import uuid
from support import command,inspect,save
from runtime import Driver as ParentDriver,Session
from atomic_io import set_qps

class Injection:
    def __init__(self,case,p,out,start):
        self.case,self.p,self.out,self.start_clock=case,p,out,start
        self.owner=uuid.uuid4().hex;self.name='lias-typed-pressure-'+self.owner[:16]
        self.settings=p['source_spec']['stressors'][case['external']]
        self.created=self.started=self.active=False
        self.ready=self.stopped=None;self.worker=None;self.last_check=0.
        self.before_stop=None;self.planned_stop=False

    def elapsed(self):return time.monotonic()-self.start_clock

    def prepare(self):
        if self.settings is None:return
        args=['docker','create','--pull','never','--name',self.name,'--label','lias.typed_pressure='+self.owner,
            '--network','none','--cpuset-cpus',self.settings['cpuset'],'--cpuset-mems','0','--memory','2g',
            '--memory-swap','2g','--pids-limit','64',self.p['source_spec']['stress_image'],
            *self.settings['arguments'],'--no-rand-seed','--timeout',str(self.p['case_deadline_seconds']+60)+'s','--metrics-brief']
        save(self.out/'stress_launch.json',{'command':args,'owner':self.owner,'container':self.name})
        command(args);self.created=True

    def pids(self):
        if not self.active:return []
        try:top=command(['docker','top',self.name,'-eo','pid,comm'])
        except subprocess.CalledProcessError:
            if not self.active:return []
            raise
        return [int(x.split()[0]) for x in top.splitlines()[1:] if x.split() and x.split()[0].isdigit()]

    def start(self):
        if not self.created or self.started:raise RuntimeError('Pressure must be precreated and start only once')
        before=self.elapsed();command(['docker','start',self.name]);self.started=self.active=True
        marker={'cpu':'stress-ng-cpu','cache':'stress-ng-cache','memory':'stress-ng-vm'}[self.case['external']]
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            info=inspect(self.name)
            if not info['State']['Running'] or info['State']['OOMKilled']:raise RuntimeError('Pressure failed during start')
            top=command(['docker','top',self.name,'-eo','pid,comm'])
            if marker in top:
                self.ready=self.elapsed();self.last_check=time.monotonic()
                pids=[int(x.split()[0]) for x in top.splitlines()[1:] if marker in x]
                if self.case['external']=='cache':
                    all_pids=self.pids()
                    command(['sudo','-n','pqos','--iface=os','-a','pid:3='+','.join(map(str,all_pids))])
                    key='shared_pressure_mask' if self.case['layout']=='shared8' else 'private_cache_pressure_mask'
                    save(self.out/'pressure_PID_COS3.json',{'pids':all_pids,'seconds':self.elapsed(),'mask':self.p['source_spec'][key]})
                save(self.out/'stress_ready.json',{'seconds':self.ready,'start_seconds':before,'top':top,'inspect':info,
                    'CAT':command(['sudo','-n','pqos','--iface=os','-s']),
                    'scope':'Worker/placement observed,not exact first hardware contention instant'})
                if self.case['external']!='cpu':
                    self.worker=Session(self.out,'pressure',0,['cache-references','cache-misses'],','.join(map(str,pids)),self.start_clock,self.p)
                return
            time.sleep(.05)
        raise TimeoutError('No live pressure worker')

    def stop(self,planned=True):
        if not self.started or not self.active:raise RuntimeError('Pressure stop must follow its active start')
        info=inspect(self.name)
        if info['Config']['Labels'].get('lias.typed_pressure')!=self.owner:raise RuntimeError('Pressure owner changed')
        if not info['State']['Running'] or info['State']['OOMKilled']:raise RuntimeError('Pressure died before requested stop')
        self.before_stop=info;save(self.out/'stress_before_planned_stop.json',info)
        self.active=False  # sampler must stop asking docker top before the container exits
        command(['docker','stop','--time','8',self.name],timeout=20)
        self.stopped=self.elapsed();self.planned_stop=planned
        save(self.out/'stress_stop.json',{'seconds':self.stopped,'planned':planned,'inspect':inspect(self.name)})

    def check_alive(self):
        if self.active and time.monotonic()-self.last_check>=2:
            state=inspect(self.name)['State'];self.last_check=time.monotonic()
            if not state['Running'] or state['OOMKilled']:raise RuntimeError('Pressure died before planned stop')
        if self.active and self.worker and self.worker.process.poll() is not None:raise RuntimeError('Pressure monitor stopped before planned stop')

    def finish(self):
        if not self.created:return {'restored':True,'started':False,'planned_stop':False}
        info=inspect(self.name)
        if info['Config']['Labels'].get('lias.typed_pressure')!=self.owner:raise RuntimeError('Refuse unowned cleanup')
        if self.active:self.stop(planned=False)
        after=inspect(self.name);save(self.out/'stress_after_stop.json',after)
        logs=subprocess.run(['docker','logs',self.name],text=True,capture_output=True,check=True)
        (self.out/'stress.log').write_text(logs.stdout+logs.stderr)
        if after['State']['Running']:raise RuntimeError('Pressure still live after stop')
        command(['docker','rm',self.name]);self.created=False
        return {'restored':not command(['docker','ps','-aq','--filter','label=lias.typed_pressure='+self.owner]).strip(),
            'started':self.started,'ready_seconds':self.ready,'stopped_seconds':self.stopped,'planned_stop':self.planned_stop,
            'oom_killed':after['State']['OOMKilled'],'exit_after_owned_stop':after['State']['ExitCode'],
            'live_before_our_stop':bool(self.before_stop and self.before_stop['State']['Running'])}

