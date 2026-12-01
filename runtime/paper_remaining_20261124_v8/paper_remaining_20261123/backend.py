"""Owned Linux/Docker I/O. Importing this module never touches hardware."""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from common import HERE, command, inspect, partition, read, save, sha
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf

IMAGE = 'sha256:ee801fa6559304196d75162411d1f0e38a7db4d17b8ff62b2fdec4ce0fa539a4'
ASSETS = {
    'freqmine': ('FM', '/PARSEC/parsec-3.0/pkgs/apps/freqmine/inst/amd64-linux.gcc/bin/freqmine', 'de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824'),
    'webdocs_250k.dat': ('FM', '/PARSEC/parsec-3.0/pkgs/apps/freqmine/run/webdocs_250k.dat', '18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce'),
    'streamcluster': ('SC', '/PARSEC/parsec-3.0/pkgs/kernels/streamcluster/inst/amd64-linux.gcc/bin/streamcluster', '31f25929af41205190b549f09e6b67199ab4bc3061e77c3a74a8135aa3f40c35'),
    'fluidanimate': ('FA', '/PARSEC/parsec-3.0/pkgs/apps/fluidanimate/inst/amd64-linux.gcc/bin/fluidanimate', 'c2d01e562a74f50db2fe95a5e3217de08f453c1b25032ec0b7c004e81c5ad7c8'),
    'in_500K.fluid': ('FA', '/PARSEC/parsec-3.0/pkgs/apps/fluidanimate/run/in_500K.fluid', '6594a0da798401882bf59def7f0911af1f95e9721c660b3f28129a54cfae8f2b'),
}


def prepare_assets():
    assets = HERE / 'assets'
    assets.mkdir(exist_ok=True)
    for name, (donor, path, digest) in ASSETS.items():
        target = assets / name
        if not target.exists():
            command(['docker', 'cp', donor + ':' + path, target], timeout=120)
        if sha(target) != digest:
            raise ValueError('Native asset identity mismatch: ' + name)
    command(['cc', '-O2', '-Wall', '-Wextra', '-o', assets / 'be_metrics', HERE / 'be_metrics.c'])
    save(assets / 'identity.json', {p.name: sha(p) for p in assets.iterdir() if p.is_file() and p.name != 'identity.json'})


def parse_report(payload):
    fields = payload.strip().splitlines()
    if len(fields) != 3 or not fields[1].startswith('RPS:'):
        raise ValueError('Unknown periodic latency report format')
    return {'harness_timestamp': fields[0], 'completed_since_last_report': int(fields[1][4:]), 'p99_ms': int(fields[2]) / 1e6}


class Application:
    def __init__(self, spec, owner):
        self.spec, self.owner = spec, owner
        self.name, self.root = spec['container'], spec['root']

    def pids(self):
        rows = command(['docker', 'top', self.name, '-eo', 'pid,comm,args']).splitlines()[1:]
        return [int(row.split(None, 2)[0]) for row in rows if len(row.split(None, 2)) == 3
                and (Path(row.split(None, 2)[2].split()[0]).name == self.spec['executable']
                     or self.name == 'specjbb' and row.split(None, 2)[1] == 'java'
                     and 'spec.jbb.JBBmain' in row)]

    def qps(self, value):
        # Fixed script, argv values; same-directory rename preserves reader atomicity.
        code = ('import os,stat,sys,tempfile\np=sys.argv[1]; s=os.stat(p); '
                'fd,t=tempfile.mkstemp(prefix=".lias_RPS_",dir=os.path.dirname(p)); '
                'os.fchmod(fd,stat.S_IMODE(s.st_mode));os.fchown(fd,s.st_uid,s.st_gid);'
                'os.write(fd,(sys.argv[2]+"\\n").encode());os.fsync(fd);os.close(fd);os.replace(t,p)')
        command(['docker', 'exec', self.name, 'python3', '-c', code, self.root + '/RPS_NOW', str(value)])
        assert int(command(['docker', 'exec', self.name, 'cat', self.root + '/RPS_NOW'])) == value

    def launch(self, case, log):
        spec = self.spec
        qps, total = case['qps_trace'][0][1], case['expected_requests']
        inputs = '/home/OSML_Artifact/apps/tailbench-v0.9/tailbench.inputs'
        env = {'TBENCH_QPS': qps, 'TBENCH_MAXREQS': total, 'TBENCH_WARMUPREQS': qps * 15,
               'TBENCH_RANDSEED': case['seed'], 'TBENCH_MINSLEEPNS': 100000 if self.name in ('xapian', 'login') else 10000,
               'LIAS_REMAINING_OWNER': self.owner}
        args = ['docker', 'exec', '--workdir', self.root]
        for key, value in env.items():
            args += ['--env', f'{key}={value}']
        if self.name in ('xapian', 'login'):
            args += ['--env', 'TBENCH_TERMS_FILE=' + inputs + '/xapian/terms.in']
            exe = [self.root + '/' + spec['executable'], '-n', str(spec['threads']), '-r', '1000000000']
            if self.name == 'xapian':
                exe += ['-d', inputs + '/xapian/wiki']
        elif self.name == 'img-dnn':
            args += ['--env', 'TBENCH_MNIST_DIR=' + inputs + '/img-dnn/mnist']
            exe = [self.root + '/img-dnn_integrated', '-r', str(spec['threads']), '-f', inputs + '/img-dnn/models/model.xml', '-n', '100000000']
        elif self.name == 'moses':
            code = 'from pathlib import Path; p=Path(%r);p.joinpath("moses.ini").write_text(p.joinpath("moses.ini.template").read_text().replace("@DATA_ROOT",%r))' % (self.root, inputs)
            command(['docker', 'exec', self.name, 'python3', '-c', code])
            exe = [self.root + '/bin/moses_integrated', '-config', self.root + '/moses.ini', '-input-file', inputs + '/moses/testTerms',
                   '-threads', str(spec['threads']), '-num-tasks', str(total + qps * 15), '-verbose', '0']
        elif self.name == 'masstree':
            exe = [self.root + '/mttest_integrated', '-j' + str(spec['threads']), 'mycsba', 'masstree']
        elif self.name == 'specjbb':
            # Do not run the legacy run.sh cleanup (which deletes results).
            script = ('source ../configs.sh; export LD_LIBRARY_PATH="$PWD/../harness:${LD_LIBRARY_PATH:-}"; '
                      'export CLASSPATH="$PWD/build/dist/jbb.jar:$PWD/build/dist/check.jar:$PWD/../harness/tbench.jar"; '
                      'exec "$JDK_PATH/bin/java" -Djava.library.path=. -XX:ParallelGCThreads="$1" '
                      '-XX:+UseSerialGC -XX:NewRatio=1 -XX:NewSize=7000m -Xms10000m -Xmx10000m '
                      '-Xrs spec.jbb.JBBmain -propfile SPECjbb_mt.props')
            exe = ['bash', '-c', script, 'lias-java', str(spec['threads'])]
        else:
            raise ValueError(self.name)
        return subprocess.Popen(args + [self.name] + exe, stdout=log, stderr=subprocess.STDOUT)

    def terminate_owned(self, pid):
        # Startup can fail before the unique PID was recorded. Inspect all
        # matching processes and require this attempt's owner before signaling.
        candidates = self.pids()
        for candidate in candidates:
            environment = subprocess.run(['sudo', '-n', 'cat', f'/proc/{candidate}/environ'], check=True, capture_output=True).stdout.split(b'\0')
            if ('LIAS_REMAINING_OWNER=' + self.owner).encode() not in environment:
                raise RuntimeError('Refuse to signal a process without the exact run owner')
        for candidate in candidates:
            command(['sudo', '-n', 'kill', '-TERM', str(candidate)])
            until = time.monotonic() + 5
            while candidate in self.pids() and time.monotonic() < until:
                time.sleep(.1)
            if candidate in self.pids():
                command(['sudo', '-n', 'kill', '-KILL', str(candidate)])
        until = time.monotonic() + 2
        while self.pids() and time.monotonic() < until:
            time.sleep(.1)
        if self.pids():
            raise RuntimeError('Owned LC remained active after termination')


class Resources:
    def __init__(self, app, out):
        self.app, self.out = app, out
        self.original = inspect(app.name)
        self.cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
        self.mapping = {int(cpu): int(cos) for cpu, cos in re.findall(r'Core (\d+),[^\n]*=> COS(\d+)', self.cat) if int(cpu) < 10}
        first = self.cat.split('L3CA COS definitions for Socket 1:')[0]
        self.masks = {cos: re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)', first)[1] for cos in (1, 2)}
        assert len(self.mapping) == 10
        self.cores, self.ways = 3, 8
        self.files = ['RPS_NOW', 'latency_of_last_second.txt', 'lats.bin']
        if app.name == 'moses':
            self.files += ['moses.ini']
        self.existed = {}
        (out / 'original').mkdir()
        (out / 'captured').mkdir()
        for name in self.files:
            check = subprocess.run(['docker', 'exec', app.name, 'test', '-f', app.root + '/' + name])
            if check.returncode not in (0, 1):
                raise RuntimeError('Cannot snapshot original file existence: ' + name)
            self.existed[name] = check.returncode == 0
            if self.existed[name]:
                command(['docker', 'cp', app.name + ':' + app.root + '/' + name, out / 'original' / name])
        save(out / 'original_resources.json', {'container': self.original, 'CAT': self.cat, 'files_existed': self.existed})
        self.created_jni_alias = False

    def prepare(self):
        # Mutation starts only after the caller holds this recovery object.
        if self.app.name == 'specjbb':
            result = subprocess.run(['docker', 'exec', self.app.name, 'python3', '-c',
                'import os,sys; sys.exit(0 if os.path.lexists(sys.argv[1]) else 1)', self.app.root + '/libtbench_jni.so'])
            if result.returncode not in (0, 1):
                raise RuntimeError('Cannot determine original JNI alias existence')
            if result.returncode == 1:
                # The RPC may time out after creation. Restore checks the exact
                # link target before removing an alias owned by this attempt.
                self.created_jni_alias = True
                command(['docker', 'exec', self.app.name, 'ln', '-s', 'libtbench_integrated_jni.so', self.app.root + '/libtbench_jni.so'])

    def apply(self, cores, ways, be=None, shared=False):
        p = partition(cores, ways, shared)
        changes = [(self.app.name, p['lc_cpus'])] + ([(be, p['be_cpus'])] if be else [])
        if cores >= self.cores:
            changes.reverse()
        for name, cpus in changes:
            command(['docker', 'update', '--cpuset-cpus=' + cpus, name])
        for cos, mask in [(2, p['be_mask']), (1, p['lc_mask'])]:
            command(['sudo', '-n', 'pqos', '--iface=os', '-e', f'llc@0:{cos}={mask}'])
        for cos, cpus in [(1, p['lc_cpus']), (2, p['be_cpus'])]:
            command(['sudo', '-n', 'pqos', '--iface=os', '-a', f'llc:{cos}={cpus}'])
        cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
        first = cat.split('L3CA COS definitions for Socket 1:')[0]
        for cos, mask in [(1, p['lc_mask']), (2, p['be_mask'])]:
            assert int(re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)', first)[1], 16) == int(mask, 16)
        assert inspect(self.app.name)['HostConfig']['CpusetCpus'] == p['lc_cpus']
        if be:
            assert inspect(be)['HostConfig']['CpusetCpus'] == p['be_cpus']
        self.cores, self.ways = cores, ways
        return {'partition': p, 'CAT': cat}

    def restore(self):
        errors = []
        if self.created_jni_alias:
            try:
                command(['docker', 'exec', self.app.name, 'python3', '-c',
                    'import os,sys\np=sys.argv[1]\nif os.path.lexists(p):\n assert os.path.islink(p) and os.readlink(p)=="libtbench_integrated_jni.so"\n os.unlink(p)',
                    self.app.root + '/libtbench_jni.so'])
            except Exception as exc:
                errors.append('JNI_alias_restore: ' + str(exc))
        for name in self.files:
            try:
                if subprocess.run(['docker', 'exec', self.app.name, 'test', '-f', self.app.root + '/' + name]).returncode == 0:
                    command(['docker', 'cp', self.app.name + ':' + self.app.root + '/' + name, self.out / 'captured' / name], timeout=60)
            except Exception as exc:
                errors.append(f'capture_{name}: {exc}')
            try:
                if self.existed[name]:
                    command(['docker', 'cp', self.out / 'original' / name, self.app.name + ':' + self.app.root + '/' + name])
                    remote = command(['docker', 'exec', self.app.name, 'sha256sum', self.app.root + '/' + name]).split()[0]
                    assert remote == sha(self.out / 'original' / name)
                else:
                    command(['docker', 'exec', self.app.name, 'python3', '-c',
                             'import os,sys; p=sys.argv[1]; os.unlink(p) if os.path.isfile(p) else None', self.app.root + '/' + name])
            except Exception as exc:
                errors.append(f'{name}: {exc}')
        jobs = [['docker', 'update', '--cpuset-cpus=' + self.original['HostConfig']['CpusetCpus'], self.app.name]]
        jobs += [['sudo', '-n', 'pqos', '--iface=os', '-e', f'llc@0:{cos}={mask}'] for cos, mask in self.masks.items()]
        jobs += [['sudo', '-n', 'pqos', '--iface=os', '-a', 'llc:' + str(cos) + '=' + ','.join(str(cpu) for cpu, value in self.mapping.items() if value == cos)] for cos in sorted(set(self.mapping.values()))]
        for job in jobs:
            try:
                command(job)
            except Exception as exc:
                errors.append(str(exc))
        try:
            assert inspect(self.app.name)['HostConfig']['CpusetCpus'] == self.original['HostConfig']['CpusetCpus']
            assert command(['sudo', '-n', 'pqos', '--iface=os', '-s']) == self.cat
        except Exception as exc:
            errors.append('resource_readback: ' + str(exc))
        return {'passed': not errors, 'errors': errors}


class NativeBE:
    def __init__(self, kind, owner, out, repeat):
        self.kind, self.owner, self.out, self.repeat = kind, owner, out, repeat
        self.name = 'lias-paper-' + owner[:16]
        self.created = False
        self.planned_stop = False

    def prepare(self, cpus):
        args = {'FM': ['/lias-input/freqmine', '/tmp/webdocs_250k.dat', '11000'],
                'SC': ['/lias-input/streamcluster', '10', '20', '128', '1000000', '200000', '5000', 'none', '/tmp/centres.txt', '20'],
                'FA': ['/lias-input/fluidanimate', '16', '500', '/lias-input/in_500K.fluid', '/tmp/out.fluid']}[self.kind]
        direct = ['/lias-input/be_metrics'] + args
        executable = ['/bin/sh', '-c', 'while :; do "$@" || exit $?; done', 'lias-repeat'] + direct if self.repeat else direct
        command(['docker', 'create', '--pull', 'never', '--name', self.name, '--label', 'lias.paper_remaining=' + self.owner,
                 '--network', 'none', '--cpuset-cpus=' + cpus, '--cpuset-mems=0', '--memory=8g', '--memory-swap=8g',
                 '--pids-limit=256', '--env', 'OMP_NUM_THREADS=20', '--workdir=/tmp',
                 '--mount', 'type=bind,src=' + str((HERE / 'assets').resolve()) + ',dst=/lias-input,readonly', IMAGE, *executable])
        self.created = True
        if self.kind == 'FM':
            command(['docker', 'cp', HERE / 'assets/webdocs_250k.dat', self.name + ':/tmp/webdocs_250k.dat'], timeout=120)
        save(self.out / 'BE_command.json', {'args': args, 'repeat_for_detection': self.repeat,
                                         'image': IMAGE, 'threads': 16 if self.kind == 'FA' else 20})

    def state(self):
        info = inspect(self.name)
        assert info['Config']['Labels'].get('lias.paper_remaining') == self.owner
        return info['State']

    def start(self):
        command(['docker', 'start', self.name])

    def stop(self):
        self.planned_stop = True
        if self.state()['Running']:
            command(['docker', 'stop', '--time', '5', self.name], timeout=15)

    def capture_and_remove(self):
        if not self.created:
            return
        state = self.state()
        save(self.out / 'BE_final_state.json', state)
        if state['Running']:
            self.stop()
        log = subprocess.run(['docker', 'logs', self.name], capture_output=True, text=True, check=True)
        (self.out / 'BE.log').write_text(log.stdout + log.stderr)
        output = {'SC': 'centres.txt', 'FA': 'out.fluid'}.get(self.kind)
        if output and state['Status'] == 'exited' and state['ExitCode'] == 0:
            command(['docker', 'cp', self.name + ':/tmp/' + output, self.out / output])
        command(['docker', 'rm', self.name])
        self.created = False


class PerfSession:
    def __init__(self, out, index, kind, events, pid, origin, interval=1000):
        self.out = out / f'{kind}_{index:03d}'
        self.out.mkdir()
        self.kind, self.index, self.events, self.origin, self.interval = kind, index, events, origin, interval
        self.started = time.monotonic()
        self.stopped = False
        self.log = (self.out / 'launcher.log').open('w')
        self.process = subprocess.Popen(['sudo', '-n', 'sh', '-c',
            'printf "%s\\n" "$$" > "$1"; shift; exec "$@"', 'sh', str(self.out / 'perf.pid'),
            'perf', 'stat', '-I', str(interval), '-x', ';', '-e', ','.join(events), '-p', str(pid), '-o', str(self.out / 'events.txt')],
            stdout=self.log, stderr=subprocess.STDOUT)
        self.reader = PerfFrames(self.out / 'events.txt', events, 10.)

    def poll(self):
        rows = self.reader.poll()
        for f in rows:
            f.update(kind=self.kind, segment=self.index, end_seconds=self.started - self.origin + f['perf_seconds'])
            f['begin_seconds'] = f['end_seconds'] - f['interval_seconds']
            f['full_interval'] = .8 * self.interval / 1000 <= f['interval_seconds'] <= 1.5 * self.interval / 1000
            f['valid'] = f['valid'] and f['full_interval']
        return rows

    def stop(self):
        if self.stopped:
            return []
        stop_perf(self.process, self.out)
        self.stopped = True
        self.log.close()
        return self.poll()

    def record(self):
        return {'kind': self.kind, 'segment': self.index, 'started_seconds': self.started - self.origin,
                'interval_ms': self.interval, 'events': self.events, 'returncode': self.process.poll(), 'folder': self.out.name}


class Reports:
    """P99 telemetry feeds stable-reference admission; publication is explicitly timestamped."""
    def __init__(self, app, origin, initial, out):
        self.app, self.origin, self.last, self.out = app, origin, initial, out
        self.rows, self.error, self.roi = [], None, None
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        try:
            with (self.out / 'reports.jsonl').open('w') as stream:
                while not self.stop_event.is_set():
                    payload = command(['docker', 'exec', self.app.name, 'cat', self.app.root + '/latency_of_last_second.txt'])
                    observed = time.monotonic() - self.origin
                    if payload != self.last:
                        self.last = payload
                        try:
                            report = parse_report(payload)
                        except ValueError:
                            self.stop_event.wait(.05)
                            continue
                        if report['p99_ms'] < 0 or report['p99_ms'] > (observed + 1) * 1000:
                            raise ValueError('Periodic latency is outside the elapsed run clock')
                        with self.lock:
                            report.update(id=len(self.rows), observed_seconds=observed,
                                          published_seconds=time.monotonic() - self.origin)
                            self.rows.append(report)
                            if self.roi is None:
                                self.roi = report['published_seconds']
                        stream.write(json.dumps(report) + '\n')
                        stream.flush()
                    self.stop_event.wait(.05)
        except Exception as exc:
            self.error = repr(exc)

    def latest(self, end):
        with self.lock:
            return next((dict(row) for row in reversed(self.rows) if row['observed_seconds'] <= end), None)

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=35)
        if self.thread.is_alive():
            raise RuntimeError('Report reader failed to stop')
        save(self.out / 'reports.json', self.rows)
