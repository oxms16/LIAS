"""Linux root runner for owned Docker workloads and fixed resctrl allocations.

Default action is offline plan validation. --execute starts hardware workloads.
No shell strings from the plan are executed. Resources are restored in finally.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid

from detection import HERE, Observers
from perf_frames import PerfFrames


def cpus(text):
    result = set()
    for part in text.split(','):
        bounds = part.split('-')
        if len(bounds) > 2:
            raise ValueError('Malformed CPU/node list')
        lo, hi = int(bounds[0]), int(bounds[-1])
        if lo < 0 or hi < lo:
            raise ValueError('Invalid CPU/node range')
        result.update(range(lo, hi+1))
    if not result:
        raise ValueError('Empty CPU/node list')
    return result


def load_plan(path):
    p = json.loads(path.read_text(encoding='utf-8-sig'))
    if p['schema'] != 1 or p['reference_rule'] != 'counter-only':
        raise ValueError('Unsupported plan contract')
    if not p['lcs'] or len(p['lcs']) > 3:
        raise ValueError('Expected one to three LC applications')
    for key in ('duration_seconds', 'warmup_seconds', 'readiness_deadline_seconds',
                'evaluation_window_seconds', 'pmu_mux_ms'):
        if not isinstance(p[key], (float, int)) or not math.isfinite(p[key]) or p[key] <= 0:
            raise ValueError('Invalid '+key)
    if not 0 < p['minimum_runtime_percent'] <= 100:
        raise ValueError('Invalid minimum runtime')
    parties = p['lcs']+p['workers']
    names = [s['name'] for s in parties]
    if len(set(names)) != len(names) or any(not re.fullmatch(r'[A-Za-z0-9_-]+', n) for n in names):
        raise ValueError('Names must be unique simple identifiers')
    used, mask = set(), 0
    configs = {}
    for s in parties:
        own, bits = cpus(s['cpus']), int(s['mask'], 16)
        cpus(s['mems'])
        if used & own or mask & bits or bits <= 0 or '01' in bin(bits >> ((bits & -bits).bit_length()-1))[2:]:
            raise ValueError('CPU sets and contiguous LLC masks must be disjoint')
        used |= own
        mask |= bits
        if s in p['lcs']:
            if s['name'] not in ('xapian', 'moses','img-dnn') or s['container'] != s['name']:
                raise ValueError('Unsupported LC container')
            for key in ('low_qps', 'high_qps', 'threads'):
                if type(s[key]) is not int or s[key] <= 0:
                    raise ValueError('Invalid LC '+key)
            if not s['root'].startswith('/'):
                raise ValueError('Container root must be absolute')
            config = json.loads((HERE/s['config']).read_text(encoding='utf-8-sig'))
            # Keep source tau provenance; suppress unrelated model-path portability.
            config.update(model_path=None, model_sha256=None, rf_features=[])
            config['resources'].update(initial_cores=len(own), max_cores=len(own),
                initial_ways=bits.bit_count(), max_ways=bits.bit_count())
            if len(own) != 3 or bits.bit_count() != 6:
                raise ValueError('Three-LC supplement requires fixed 3 cores and 6 ways')
            if p.get('phase')=='calibration':
                config['learning']['initial_tau']=0.
            else:
                from calibration import verify_registered_config
                verify_registered_config(p,s,config)
            configs[s['name']] = config
        elif s['kind'] not in ('cpu', 'cache', 'memory', 'FM', 'SC'):
            raise ValueError('Unsupported worker')
    previous = -1
    active = set()
    for event in p['events']:
        at = event['at']
        if not isinstance(at, (int, float)) or not math.isfinite(at) or not previous <= at < p['duration_seconds']:
            raise ValueError('Events must be ordered within duration')
        previous = at
        name, kind = event['target'], event['kind']
        if kind == 'qps':
            if name not in configs or type(event['value']) is not int or event['value'] <= 0:
                raise ValueError('Invalid QPS target/value')
        elif kind == 'start':
            if name in configs or name not in names or name in active:
                raise ValueError('Invalid worker start')
            active.add(name)
        elif kind == 'stop':
            if name not in active:
                raise ValueError('Stop without start')
            active.remove(name)
        else:
            raise ValueError('Unknown event kind')
        if at <= p['readiness_deadline_seconds']:
            raise ValueError('Events must follow independent reference-readiness check')
    if active:
        raise ValueError('Workers need explicit stop events')
    Observers(configs)  # exercise upstream schema checks without hardware
    return p, configs


def cmd(argv, timeout=30):
    return subprocess.run([str(x) for x in argv], check=True, text=True,
                          capture_output=True, timeout=timeout).stdout


def inspect(name):
    return json.loads(cmd(['docker', 'inspect', name]))[0]


def dump(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n', encoding='utf-8')


def finite_json(value):
    """Keep invalid perf samples loggable; unmodified perf.txt retains raw tokens."""
    if isinstance(value, float) and not math.isfinite(value): return None
    if isinstance(value, dict): return {k:finite_json(v) for k,v in value.items()}
    if isinstance(value, list): return [finite_json(v) for v in value]
    return value


def request_budget(plan,spec):
    peak=max([spec['low_qps']]+[e['value'] for e in plan['events']
        if e['kind']=='qps' and e['target']==spec['name']])
    # Bounded headroom covers model startup and observation setup; no 100M-task input preload.
    return math.ceil(peak*(plan['duration_seconds']+plan['warmup_seconds']+60))


class Hardware:
    def __init__(self, plan, out):
        self.p, self.out = plan, out
        self.owner = uuid.uuid4().hex
        self.groups, self.original, self.processes, self.logs = [], {}, [], []
        self.workers, self.lc_pids, self.perfs = {}, {}, {}
        self.mux_original = {}
        self.reused_original = {}
        self.resctrl = Path('/sys/fs/resctrl')

    def pids(self, s):
        rows = cmd(['docker', 'top', s['container'], '-eo', 'pid,comm,args']).splitlines()[1:]
        return [int(r.split()[0]) for r in rows if len(r.split(None, 2)) == 3
                and Path(r.split(None, 2)[2].split()[0]).name == s['executable']]

    def preflight(self):
        if sys.platform != 'linux' or os.geteuid() != 0:
            raise RuntimeError('Hardware execution requires Linux root')
        for tool in ('docker', 'perf'):
            cmd([tool, '--version'])
        parties = self.p['lcs']+self.p['workers']
        assigned = set().union(*(cpus(s['cpus']) for s in parties))
        online = cpus(Path('/sys/devices/system/cpu/online').read_text().strip())
        if not assigned <= online:
            raise RuntimeError('Assigned CPUs are not online')
        for s in parties:
            for cpu in cpus(s['cpus']):
                base = Path(f'/sys/devices/system/cpu/cpu{cpu}')
                siblings = cpus((base/'topology/thread_siblings_list').read_text().strip())
                if siblings & (assigned-cpus(s['cpus'])):
                    raise RuntimeError('SMT siblings span different participants')
                caches = [c for c in (base/'cache').glob('index*') if (c/'level').read_text().strip() == '3']
                if len(caches) != 1 or int((caches[0]/'id').read_text()) != self.p['cache_domain']:
                    raise RuntimeError('Assigned CPU is outside configured L3 domain')
            if not cpus(s['mems']) <= cpus(Path('/sys/devices/system/node/online').read_text().strip()):
                raise RuntimeError('Unknown memory node')
        root_schema = (self.resctrl/'schemata').read_text()
        domains = dict(x.split('=') for x in next(l.strip() for l in root_schema.splitlines() if l.strip().startswith('L3:'))[3:].strip().split(';'))
        available = int((self.resctrl/'info/L3/cbm_mask').read_text(), 16)
        minimum = int((self.resctrl/'info/L3/min_cbm_bits').read_text())
        for s in parties:
            bits = int(s['mask'], 16)
            if bits & ~available or bits.bit_count() < minimum:
                raise RuntimeError('LLC mask is unsupported on this hardware')
        reuse = self.p.get('reuse_resctrl_groups',[])
        if reuse and (len(reuse)<len(parties) or len(set(reuse))!=len(reuse)
                      or any(not re.fullmatch(r'COS[0-9]+',name) for name in reuse)):
            raise RuntimeError('Invalid explicit reusable resctrl groups')
        for name in reuse:
            group=self.resctrl/name
            if not (group/'tasks').exists() or (group/'tasks').read_text().strip():
                raise RuntimeError('Reusable group has live task associations: '+name)
        for group in self.resctrl.iterdir():
            if group.is_dir() and group.name not in reuse and (group/'cpus_list').exists() and cpus_or_empty(group/'cpus_list') & assigned:
                raise RuntimeError('Requested CPUs already belong to another resctrl group: '+str(group))
        snapshots = {}
        for s in self.p['lcs']:
            info = inspect(s['container'])
            if not info['State']['Running'] or self.pids(s):
                raise RuntimeError('LC container must be running with no active benchmark: '+s['name'])
            snapshots[s['name']] = info
            cmd(['docker', 'exec', s['container'], 'test', '-x', s['root']+'/'+('bin/' if s['name']=='moses' else '')+s['executable']])
        dump(self.out/'preflight.json', dict(containers=snapshots, root_schemata=root_schema,
             parties=parties, online_cpus=sorted(online),
             note='CPU and LLC shares disjoint; memory bandwidth/controller remain shared'))
        self.domains = domains

    def group_for(self,s):
        reuse=self.p.get('reuse_resctrl_groups',[])
        if reuse:
            index=next(i for i,item in enumerate(self.p['lcs']+self.p['workers']) if item['name']==s['name'])
            return self.resctrl/reuse[index]
        return self.resctrl/('lias_'+self.owner[:12]+'_'+s['name'])

    def setup(self):
        # Snapshot mutable files and container resources before any mutation.
        for s in self.p['lcs']:
            directory = self.out/s['name']; directory.mkdir()
            original = directory/'original'; original.mkdir()
            state = dict(spec=s, info=inspect(s['container']), files={})
            self.original[s['name']] = state
            for filename in ('RPS_NOW', 'latency_of_last_second.txt', 'lats.bin', 'moses.ini'):
                path = s['root']+'/'+filename
                exists = subprocess.run(['docker', 'exec', s['container'], 'test', '-f', path], capture_output=True).returncode
                if exists not in (0, 1):
                    raise RuntimeError('Could not inspect original file')
                state['files'][filename] = exists == 0
                if exists == 0:
                    cmd(['docker', 'cp', '-a', s['container']+':'+path, original/filename])
            dump(directory/'original.json', state)
        for file in sorted(Path('/sys/bus/event_source/devices').glob('cpu*/perf_event_mux_interval_ms')):
            self.mux_original[str(file)] = file.read_text()
        if not self.mux_original:
            raise RuntimeError('Cannot find PMU multiplex interval control')
        dump(self.out/'pmu_original.json', self.mux_original)
        for file in self.mux_original:
            Path(file).write_text(str(self.p['pmu_mux_ms']))
            if int(Path(file).read_text()) != self.p['pmu_mux_ms']:
                raise RuntimeError('PMU setting read-back mismatch')
        for name in self.p.get('reuse_resctrl_groups',[]):
            group=self.resctrl/name
            self.reused_original[name] = {key:(group/key).read_text() for key in ('cpus_list','schemata')}
        dump(self.out/'resctrl_original.json',self.reused_original)
        for s in self.p['lcs']+self.p['workers']:
            group = self.group_for(s)
            if not self.reused_original:
                group.mkdir(); self.groups.append(group)
            domains = dict(self.domains)
            if group.name in self.reused_original:
                original_line=next(l.strip() for l in self.reused_original[group.name]['schemata'].splitlines()
                                   if l.strip().startswith('L3:'))
                domains=dict(x.split('=') for x in original_line[3:].split(';'))
            domains[str(self.p['cache_domain'])] = s['mask']
            (group/'schemata').write_text('L3:'+ ';'.join(k+'='+v for k,v in domains.items())+'\n')
            (group/'cpus_list').write_text(s['cpus'])
            if s in self.p['lcs']:
                cmd(['docker', 'update', '--cpuset-cpus='+s['cpus'], '--cpuset-mems='+s['mems'], s['container']])
        self.verify()

    def qps(self, s, value):
        code = '''import os,stat,sys,tempfile
p=sys.argv[1]
s=os.stat(p) if os.path.exists(p) else None
fd,t=tempfile.mkstemp(prefix=".lias-rps-",dir=os.path.dirname(p))
try:
    os.fchmod(fd,stat.S_IMODE(s.st_mode) if s else 0o644)
    if s: os.fchown(fd,s.st_uid,s.st_gid)
    os.write(fd,(sys.argv[2]+"\\n").encode());os.fsync(fd)
finally: os.close(fd)
os.replace(t,p)
'''
        cmd(['docker', 'exec', s['container'], 'python3', '-c', code, s['root']+'/RPS_NOW', str(value)])
        if int(cmd(['docker','exec',s['container'],'cat',s['root']+'/RPS_NOW'])) != value:
            raise RuntimeError('QPS file read-back failed')

    def launch_lc(self, s):
        self.qps(s, s['low_qps'])
        inputs = ROOT_INPUTS
        args = ['docker', 'exec', '--workdir', s['root']]
        budget=request_budget(self.p,s)
        env = dict(TBENCH_QPS=s['low_qps'], TBENCH_MAXREQS=budget,
                   TBENCH_WARMUPREQS=s['low_qps']*15, TBENCH_RANDSEED=self.p['seed'],
                   TBENCH_MINSLEEPNS=100000 if s['name']=='xapian' else 10000,
                   LIAS_CONCURRENT_OWNER=self.owner)
        if s['name'] == 'xapian':
            env['TBENCH_TERMS_FILE'] = inputs+'/xapian/terms.in'
            exe = [s['root']+'/'+s['executable'], '-n', str(s['threads']), '-r', '1000000000', '-d', inputs+'/xapian/wiki']
        elif s['name']=='img-dnn':
            env['TBENCH_MNIST_DIR']=inputs+'/img-dnn/mnist'
            exe=[s['root']+'/'+s['executable'],'-r',str(s['threads']),
                 '-f',inputs+'/img-dnn/models/model.xml','-n','100000000']
        else:
            sentences=int(cmd(['docker','exec',s['container'],'wc','-l',inputs+'/moses/testTerms']).split()[0])
            if budget+s['low_qps']*15>sentences:
                raise RuntimeError('Moses request budget exceeds input sentences')
            code = 'from pathlib import Path; p=Path(__import__("sys").argv[1]); p.joinpath("moses.ini").write_text(p.joinpath("moses.ini.template").read_text().replace("@DATA_ROOT",__import__("sys").argv[2]))'
            cmd(['docker','exec',s['container'],'python3','-c',code,s['root'],inputs])
            exe = [s['root']+'/bin/'+s['executable'], '-config', s['root']+'/moses.ini', '-input-file', inputs+'/moses/testTerms',
                   '-threads',str(s['threads']),'-num-tasks',str(budget+s['low_qps']*15),'-verbose','0']
        for k,v in env.items():
            args += ['--env', f'{k}={v}']
        log = (self.out/s['name']/'application.log').open('w'); self.logs.append(log)
        process = subprocess.Popen(args+[s['container']]+exe, stdout=log, stderr=subprocess.STDOUT)
        self.processes.append(process)
        deadline = time.monotonic()+30
        while time.monotonic() < deadline:
            pids = self.pids(s)
            if len(pids) == 1:
                pid = pids[0]
                if ('LIAS_CONCURRENT_OWNER='+self.owner).encode() not in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
                    raise RuntimeError('LC PID ownership mismatch')
                self.lc_pids[s['name']] = pid
                return
            if process.poll() is not None:
                raise RuntimeError('LC launch exited; see application.log')
            time.sleep(.1)
        raise RuntimeError('LC startup timed out')

    def verify(self):
        for s in self.p['lcs']+self.p['workers']:
            group = self.group_for(s)
            if cpus_or_empty(group/'cpus_list') != cpus(s['cpus']):
                raise RuntimeError('resctrl CPU assignment drift')
            l3 = next(l.strip() for l in (group/'schemata').read_text().splitlines() if l.strip().startswith('L3:'))
            if int(dict(x.split('=') for x in l3[3:].split(';'))[str(self.p['cache_domain'])],16) != int(s['mask'],16):
                raise RuntimeError('LLC mask drift')
            if s in self.p['lcs']:
                host = inspect(s['container'])['HostConfig']
                if cpus(host['CpusetCpus']) != cpus(s['cpus']) or cpus(host['CpusetMems']) != cpus(s['mems']):
                    raise RuntimeError('LC container allocation drift')
                pid = self.lc_pids.get(s['name'])
                if pid:
                    for status in Path(f'/proc/{pid}/task').glob('*/status'):
                        allowed = re.search(r'Cpus_allowed_list:\s*(\S+)',status.read_text())[1]
                        if not cpus(allowed) <= cpus(s['cpus']):
                            raise RuntimeError('LC thread escaped its CPU allocation')

    def worker(self, s, start, prepare=False):
        name = 'lias-concurrent-'+self.owner[:12]+'-'+s['name'].lower()
        if not start:
            info = inspect(name)
            if info['Config']['Labels'].get('lias.concurrent') != self.owner:
                raise RuntimeError('Worker ownership mismatch')
            cmd(['docker','stop','-t','5',name])
            return dict(container=name, state=inspect(name)['State'])
        if s['name'] in self.workers:
            if prepare: raise RuntimeError('Worker already created')
            if inspect(name)['Config']['Labels'].get('lias.concurrent') != self.owner:
                raise RuntimeError('Worker ownership mismatch')
            return self.start_worker(s,name)
        kind = s['kind']
        if kind in ('FM','SC'):
            assets = self.out/('assets_'+kind); assets.mkdir()
            source = {'FM': [('freqmine','/PARSEC/parsec-3.0/pkgs/apps/freqmine/inst/amd64-linux.gcc/bin/freqmine'),
                             ('webdocs_250k.dat','/PARSEC/parsec-3.0/pkgs/apps/freqmine/run/webdocs_250k.dat')],
                      'SC': [('streamcluster','/PARSEC/parsec-3.0/pkgs/kernels/streamcluster/inst/amd64-linux.gcc/bin/streamcluster')]}[kind]
            for filename,path in source:
                cmd(['docker','cp',kind+':'+path,assets/filename], timeout=120)
                if hashlib.sha256((assets/filename).read_bytes()).hexdigest() != ASSET_HASHES[filename]:
                    raise RuntimeError('Native BE asset hash mismatch: '+filename)
            image = inspect(kind)['Image']
            args = ['/lias-input/freqmine','/tmp/webdocs_250k.dat','11000'] if kind=='FM' else [
                '/lias-input/streamcluster','10','20','128','1000000','200000','5000','none','/tmp/centres.txt',str(len(cpus(s['cpus'])))]
            # Repeated successful native executions maintain pressure over the observation window.
            exe = ['/bin/sh','-c','while :; do "$@" || exit $?; done','lias-repeat']+args
            mount = ['--mount','type=bind,src='+str(assets.resolve())+',dst=/lias-input,readonly']
        else:
            image = self.p['stress_image']
            args = {'cpu':['--cpu','2'], 'cache':['--cache','2','--cache-size','8M'],
                    'memory':['--vm','2','--vm-bytes','512M','--vm-keep','--vm-method','write64']}[kind]
            exe = ['stress-ng']+args+['--timeout',str(int(self.p['duration_seconds']))+'s','--metrics-brief']
            mount = []
        cmd(['docker','create','--pull','never','--name',name,'--label','lias.concurrent='+self.owner,
             '--network','none','--cpuset-cpus='+s['cpus'],'--cpuset-mems='+s['mems'],
             '--memory','8g','--memory-swap','8g','--pids-limit','256','--workdir','/tmp',
             '--env','OMP_NUM_THREADS='+str(len(cpus(s['cpus']))),'--entrypoint',exe[0],*mount,image,*exe[1:]])
        self.workers[s['name']] = name
        if kind == 'FM':
            cmd(['docker','cp',assets/'webdocs_250k.dat',name+':/tmp/webdocs_250k.dat'],timeout=120)
        if not prepare: return self.start_worker(s,name)
        return dict(container=name, argv=exe, state=inspect(name)['State'], image=image)

    def start_worker(self,s,name):
        cmd(['docker','start',name])
        marker={'FM':'freqmine','SC':'streamcluster','cpu':'stress-ng-cpu',
                'cache':'stress-ng-cache','memory':'stress-ng-vm'}[s['kind']]
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            info=inspect(name)
            if not info['State']['Running'] or info['State']['OOMKilled']:
                raise RuntimeError('Worker failed during launch: '+name)
            host=info['HostConfig']
            if cpus(host['CpusetCpus'])!=cpus(s['cpus']) or cpus(host['CpusetMems'])!=cpus(s['mems']):
                raise RuntimeError('Worker placement mismatch')
            top=cmd(['docker','top',name,'-eo','pid,comm,args'])
            if marker in top:
                return dict(container=name,state=info['State'],top=top,
                            scope='Worker observed; not exact first contention timestamp')
            time.sleep(.05)
        raise RuntimeError('No live native pressure worker observed: '+name)

    def cleanup(self):
        errors = []
        def attempt(label, action):
            try: action()
            except BaseException as e: errors.append(label+': '+repr(e))
        # Only exact owned perf process groups are signalled.
        for name, (process, log) in self.perfs.items():
            def stop_perf(process=process):
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGINT)
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid,signal.SIGKILL); process.wait(timeout=5)
            attempt('perf '+name, stop_perf)
        for name in self.workers.values():
            def remove(name=name):
                if inspect(name)['Config']['Labels'].get('lias.concurrent') != self.owner:
                    raise RuntimeError('Refuse to remove unowned container')
                try:
                    result = subprocess.run(['docker','logs',name],capture_output=True,text=True,timeout=30,check=True)
                    (self.out/(name+'.log')).write_text(result.stdout+result.stderr,encoding='utf-8')
                finally:
                    cmd(['docker','rm','-f',name])
            attempt('worker '+name, remove)
        # Search even partially launched LCs; refuse to signal an unowned PID.
        for s in self.p['lcs']:
            def stop_lc(s=s):
                for pid in self.pids(s):
                    if ('LIAS_CONCURRENT_OWNER='+self.owner).encode() not in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
                        raise RuntimeError('Refuse to signal unowned LC')
                    os.kill(pid, signal.SIGTERM)
                until = time.monotonic()+5
                while self.pids(s) and time.monotonic()<until: time.sleep(.1)
                for pid in self.pids(s):
                    if ('LIAS_CONCURRENT_OWNER='+self.owner).encode() not in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
                        raise RuntimeError('Ownership changed')
                    os.kill(pid,signal.SIGKILL)
                until=time.monotonic()+3
                while self.pids(s) and time.monotonic()<until:time.sleep(.1)
                if self.pids(s):raise RuntimeError('Owned LC did not stop')
            if s['name'] in self.original:
                attempt('LC stop '+s['name'], stop_lc)
        for process in self.processes:
            attempt('LC docker exec reap', lambda process=process: process.wait(timeout=10))
        for group in reversed(self.groups):
            attempt('resctrl '+str(group), group.rmdir)
        for name,old in self.reused_original.items():
            attempt('resctrl mask '+name,lambda name=name,old=old:
                (self.resctrl/name/'schemata').write_text(old['schemata']))
        for name,old in self.reused_original.items():
            attempt('resctrl CPU mapping '+name,lambda name=name,old=old:
                (self.resctrl/name/'cpus_list').write_text(old['cpus_list']))
        for name,old in self.reused_original.items():
            def verify_restored(name=name,old=old):
                if any((self.resctrl/name/key).read_text()!=value for key,value in old.items()):
                    raise RuntimeError('resctrl restoration mismatch')
            attempt('resctrl restore read-back '+name,verify_restored)
        for state in self.original.values():
            s, info = state['spec'], state['info']
            for filename, existed in state['files'].items():
                target = s['container']+':'+s['root']+'/'+filename
                if existed:
                    attempt('restore '+target, lambda target=target,filename=filename,s=s:
                        cmd(['docker','cp','-a',self.out/s['name']/'original'/filename,target]))
                else:
                    attempt('remove generated '+target, lambda filename=filename,s=s:
                        cmd(['docker','exec',s['container'],'rm','-f','--',s['root']+'/'+filename]))
            def restore(s=s,info=info):
                host = info['HostConfig']
                cmd(['docker','update','--cpuset-cpus='+host['CpusetCpus'],
                     '--cpuset-mems='+host['CpusetMems'],s['container']])
                current = inspect(s['container'])['HostConfig']
                if any(current[k] != host[k] for k in ('CpusetCpus','CpusetMems')):
                    raise RuntimeError('Resource restoration read-back mismatch')
            attempt('restore allocation '+s['name'],restore)
        for file,value in self.mux_original.items():
            def restore_mux(file=file,value=value):
                Path(file).write_text(value)
                if Path(file).read_text() != value: raise RuntimeError('PMU restore mismatch')
            attempt('PMU '+file,restore_mux)
        for log in self.logs: attempt('close log',log.close)
        for process,log in self.perfs.values(): attempt('close perf log',log.close)
        dump(self.out/'restoration.json',dict(ok=not errors,errors=errors))
        return errors


def cpus_or_empty(path):
    text = path.read_text().strip()
    return cpus(text) if text else set()


ROOT_INPUTS = '/home/OSML_Artifact/apps/tailbench-v0.9/tailbench.inputs'
ASSET_HASHES = {
    'freqmine':'de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824',
    'webdocs_250k.dat':'18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce',
    'streamcluster':'31f25929af41205190b549f09e6b67199ab4bc3061e77c3a74a8135aa3f40c35'}


def execute(p, configs, out):
    if sys.platform != 'linux': raise RuntimeError('Hardware execution requires Linux')
    out.mkdir(parents=True, exist_ok=False)
    dump(out/'plan.json',p); dump(out/'effective_configs.json',configs)
    dump(out/'source_hashes.json',{str(f.relative_to(HERE)).replace('\\','/'):
        hashlib.sha256(f.read_bytes()).hexdigest() for f in HERE.rglob('*')
        if f.is_file() and f.suffix in ('.py','.json','.md','.txt')
        and not any(x in ('__pycache__','runs','dist') for x in f.relative_to(HERE).parts)})
    hardware = Hardware(p,out)
    error, restoration = None, []
    def interrupted(signum, frame): raise KeyboardInterrupt('Signal '+str(signum))
    old_handlers = {sig:signal.signal(sig, interrupted) for sig in (signal.SIGTERM,signal.SIGINT)}
    try:
        import fcntl
        inherited=os.environ.get('LIAS_EXPERIMENT_LEASE_FD')
        lease_path=p.get('global_lock','/var/lock/lias-concurrent-detection.lock')
        if inherited is not None:
            fd=int(inherited)
            if os.fstat(fd).st_ino!=os.stat(lease_path).st_ino or os.fstat(fd).st_dev!=os.stat(lease_path).st_dev:
                raise RuntimeError('Inherited lease is not the project lock')
            lock_context=os.fdopen(os.dup(fd),'a')
        else:lock_context=open(lease_path,'a')
        with lock_context as lock:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                hardware.preflight(); hardware.setup()
                for s in p['workers']: hardware.worker(s,True,prepare=True)
                for s in p['lcs']: hardware.launch_lc(s)
                time.sleep(p['warmup_seconds'])
                monitor(p,configs,out,hardware)
            finally:
                for sig in old_handlers: signal.signal(sig,signal.SIG_IGN)
                restoration = hardware.cleanup()
    except BaseException as e:
        error = repr(e)
    finally:
        for sig,handler in old_handlers.items(): signal.signal(sig,handler)
    dump(out/'status.json',dict(ok=error is None and not restoration,error=error,
                              restoration_errors=restoration))
    if error or restoration: raise RuntimeError('Experiment failed: '+str(error or restoration))


def monitor(p, configs, out, hardware):
    observers = Observers(configs)
    start = time.monotonic()
    readers, offsets, last_reports, ready = {}, {}, {}, set()
    for s in p['lcs']:
        name = s['name']; events = observers.engines[name].config.detection_features
        log = (out/name/'perf_launcher.log').open('w')
        offsets[name] = time.monotonic()-start
        proc = subprocess.Popen(['perf','stat','-I','1000','-x',';','-e',','.join(events),
            '-p',str(hardware.lc_pids[name]),'-o',str(out/name/'perf.txt')],
            stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        hardware.perfs[name] = proc,log
        readers[name] = PerfFrames(out/name/'perf.txt',events,p['minimum_runtime_percent'])
    pending = list(p['events']); active = set(); last_check = -10
    with (out/'frames.jsonl').open('w') as frames, (out/'signals.jsonl').open('w') as signals, \
         (out/'events.jsonl').open('w') as events_log, (out/'reports.jsonl').open('w') as reports:
        while time.monotonic()-start < p['duration_seconds']:
            now = time.monotonic()-start
            for s in p['lcs']:
                name = s['name']
                if hardware.perfs[name][0].poll() is not None or not Path(f'/proc/{hardware.lc_pids[name]}').exists():
                    raise RuntimeError('LC or perf exited unexpectedly: '+name)
                for row in readers[name].poll():
                    end = offsets[name]+row['perf_seconds']
                    row.update(begin_seconds=end-row['interval_seconds'],end_seconds=end,
                               observed_seconds=time.monotonic()-start,
                               full_interval=.8<=row['interval_seconds']<=1.5)
                    frame = dict(application=name, **row)
                    frames.write(json.dumps(finite_json(frame),allow_nan=False)+'\n'); frames.flush()
                    result = observers.observe(name,row)
                    signals.write(json.dumps(result,allow_nan=False)+'\n'); signals.flush()
                    if result['signals']['ucl_ready']: ready.add(name)
            if now >= p['readiness_deadline_seconds'] and ready != set(configs):
                raise RuntimeError('Reference/UCL readiness failed; preserve this outcome: '+str(set(configs)-ready))
            while pending and now >= pending[0]['at']:
                event = pending.pop(0); before=time.monotonic()-start
                if event['kind']=='qps':
                    s = next(s for s in p['lcs'] if s['name']==event['target'])
                    hardware.qps(s,event['value']); detail={'qps_file_readback':event['value']}
                else:
                    s = next(s for s in p['workers'] if s['name']==event['target'])
                    detail = hardware.worker(s,event['kind']=='start')
                    if event['kind']=='start': active.add(s['name'])
                    else: active.remove(s['name'])
                events_log.write(json.dumps(dict(event,begin_seconds=before,
                    acknowledged_seconds=time.monotonic()-start,detail=detail))+'\n'); events_log.flush()
                now=time.monotonic()-start
            if now-last_check >= 2:
                hardware.verify()
                for worker in active:
                    state=inspect(hardware.workers[worker])['State']
                    if not state['Running'] or state['OOMKilled']:
                        raise RuntimeError('Worker stopped before scheduled stop: '+worker)
                for s in p['lcs']:
                    raw = cmd(['docker','exec',s['container'],'cat',s['root']+'/latency_of_last_second.txt'])
                    if raw != last_reports.get(s['name']):
                        reports.write(json.dumps(dict(application=s['name'],observed_seconds=time.monotonic()-start,
                                                     raw_report=raw))+'\n'); reports.flush()
                        last_reports[s['name']] = raw
                last_check=now
            time.sleep(.05)
    dump(out/'observer_snapshots.json',{n:e.snapshot() for n,e in observers.engines.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--out',type=Path)
    args = parser.parse_args()
    plan,configs=load_plan(args.plan)
    if args.execute:
        if args.out is None: parser.error('--execute requires a fresh --out directory')
        execute(plan,configs,args.out.resolve())
    else:
        print(json.dumps(dict(valid=True,applications=list(configs),
            allocations=plan['lcs']+plan['workers'],events=plan['events']),indent=2))
