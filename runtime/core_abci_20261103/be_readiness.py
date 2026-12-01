"""One bounded native freqmine task in a new, owned disposable container."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = 'sha256:ee801fa6559304196d75162411d1f0e38a7db4d17b8ff62b2fdec4ce0fa539a4'
ASSETS = {
    'freqmine': ('/PARSEC/parsec-3.0/pkgs/apps/freqmine/inst/amd64-linux.gcc/bin/freqmine',
                 'de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824'),
    'webdocs_250k.dat': ('/PARSEC/parsec-3.0/pkgs/apps/freqmine/run/webdocs_250k.dat',
                         '18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce'),
}


def command(args, timeout=30):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout).stdout


def save(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def inspect(name):
    return json.loads(command(['docker', 'inspect', name]))[0]


def memory_peak(pid):
    if not pid:
        return None
    try:
        lines = Path(f'/proc/{pid}/cgroup').read_text().splitlines()
        for line in lines:
            _, controllers, path = line.split(':', 2)
            target = (Path('/sys/fs/cgroup')/path.lstrip('/')/'memory.peak'
                      if not controllers else
                      Path('/sys/fs/cgroup/memory')/path.lstrip('/')/'memory.max_usage_in_bytes')
            if not controllers or 'memory' in controllers.split(','):
                return int(target.read_text().strip())
    except (FileNotFoundError, PermissionError, ValueError):
        return None
    return None


def run(out):
    out.mkdir(parents=True, exist_ok=False)
    owner = uuid.uuid4().hex
    name = 'lias-core-be-'+owner[:16]
    protocol = {
        'version': 'native-freqmine-readiness-v2', 'role': 'development execution check',
        'cpuset': '3-9', 'numa': '0', 'threads': 20, 'llc': 'preserve current CAT, no changes',
        'memory_bytes': 8*1024**3, 'deadline_seconds': 180,
        'input': 'native webdocs_250k.dat, minimum support 11000',
        'input_copy': 'freqmine opens r+b: prepare private writable /tmp copy before starting; donor and host assets preserved',
        'success': 'one normal exit0 task, noOOM, original donors unchanged, owned container removed',
        'not_evaluated': 'LC latency, source diagnosis, strategy benefit or IPC-based throughput',
    }
    save(out/'protocol.json', protocol)
    donors = {n: inspect(n) for n in ['FM', 'SC']}
    cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
    (out/'cat_before.txt').write_text(cat)
    save(out/'donors_before.json', donors)
    assets = HERE/'assets'
    assets.mkdir(exist_ok=True)
    created = started = False
    failure = None
    cleanup_errors = []
    records = []
    elapsed = None
    final_state = None
    t0 = None
    peak = None
    try:
        for n in ['FM', 'SC', 'xapian', 'moses', 'img-dnn']:
            top = command(['docker', 'top', n, '-eo', 'pid,comm'])
            if any(x in top for x in ['freqmine', 'streamcluster', 'xapian_integrat', 'moses_integrat', 'img-dnn_integrat']):
                raise RuntimeError('Benchmark already active in '+n)
        if command(['docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE]).strip() != IMAGE:
            raise RuntimeError('Unexpected locally available image')
        for filename, (source, expected) in ASSETS.items():
            if command(['docker', 'exec', 'FM', 'sha256sum', source]).split()[0] != expected:
                raise RuntimeError('Donor asset changed: '+filename)
            dest = assets/filename
            if not dest.exists():
                command(['docker', 'cp', 'FM:'+source, str(dest)], timeout=60)
            if sha(dest) != expected:
                raise RuntimeError('Copied asset hash mismatch: '+filename)
        args = ['docker', 'create', '--pull', 'never', '--name', name,
                '--label', 'lias.core_be='+owner, '--network', 'none', '--cpuset-cpus', '3-9',
                '--cpuset-mems', '0', '--memory', '8g', '--memory-swap', '8g', '--pids-limit', '256',
                '--mount', 'type=bind,src='+str(assets)+',dst=/lias-input,readonly',
                '--env', 'OMP_NUM_THREADS=20', '--workdir', '/tmp', IMAGE,
                '/lias-input/freqmine', '/tmp/webdocs_250k.dat', '11000']
        save(out/'launch.json', {'command': args, 'owner': owner, 'name': name,
                                 'source_sha256': sha(__file__), 'assets': ASSETS,
                                 'utc': datetime.now(timezone.utc).isoformat()})
        command(args)
        created = True
        prepared = time.monotonic()
        command(['docker', 'cp', str(assets/'webdocs_250k.dat'), name+':/tmp/webdocs_250k.dat'], timeout=60)
        save(out/'input_preparation.json', {'private_copy_seconds': time.monotonic()-prepared,
                                          'outside_task_timer': True, 'reason': 'native source data.cpp fopen r+b'})
        t0 = time.monotonic()
        command(['docker', 'start', name])
        started = True
        while True:
            state = inspect(name)['State']
            elapsed = time.monotonic()-t0
            observed = memory_peak(state['Pid'])
            if observed is not None:
                peak = max(peak or 0, observed)
            records.append({'seconds_since_start_request': elapsed, 'state': state,
                            'observed_cgroup_peak_bytes': observed})
            if not state['Running']:
                final_state = state
                break
            if elapsed >= protocol['deadline_seconds']:
                raise TimeoutError('Native task exceeded predeclared 180s; preserve this failed attempt')
            time.sleep(.5)
        if final_state['ExitCode'] != 0 or final_state['OOMKilled']:
            raise RuntimeError('BE did not complete normally')
    except BaseException as exc:
        failure = type(exc).__name__+': '+str(exc)
    finally:
        if created:
            try:
                d = inspect(name)
                if d['Config']['Labels'].get('lias.core_be') != owner:
                    raise RuntimeError('Refuse cleanup without matching ownership label')
                save(out/'container_before_cleanup.json', d)
                if d['State']['Running']:
                    command(['docker', 'stop', '--time', '5', name], timeout=15)
                save(out/'container_after_stop.json', inspect(name))
                logs = subprocess.run(['docker', 'logs', name], capture_output=True, text=True, check=True)
                (out/'benchmark.log').write_text(logs.stdout+logs.stderr)
                command(['docker', 'rm', name])
            except BaseException as exc:
                cleanup_errors.append(type(exc).__name__+': '+str(exc))
        save(out/'state_samples.json', records)
    donor_checks = {n: inspect(n) == donors[n] for n in donors}
    asset_checks = {n: command(['docker', 'exec', 'FM', 'sha256sum', src]).split()[0] == expected
                    for n, (src, expected) in ASSETS.items()}
    checks = {
        'normal_task_exit': final_state is not None and final_state['ExitCode'] == 0,
        'no_oom': final_state is not None and not final_state['OOMKilled'],
        'driver_succeeded': failure is None, 'cleanup_succeeded': not cleanup_errors,
        'donors_unchanged': all(donor_checks.values()), 'donor_assets_unchanged': all(asset_checks.values()),
        'host_assets_unchanged': all((assets/n).exists() and sha(assets/n) == expected for n, (_, expected) in ASSETS.items()),
        'cat_unchanged': command(['sudo', '-n', 'pqos', '--iface=os', '-s']) == cat,
        'no_owned_container': not command(['docker', 'ps', '-aq', '--filter', 'label=lias.core_be='+owner]).strip(),
    }
    result = {'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks,
              'failure': failure, 'cleanup_errors': cleanup_errors,
              'completed_tasks': int(bool(checks['normal_task_exit'] and checks['no_oom'])),
              'start_request_to_observed_exit_seconds': elapsed,
              'container_state_on_exit': final_state, 'sampled_peak_memory_bytes': peak,
              'timing_scope': 'includes Docker start call and <=0.5s+inspect polling lag; not isolated compute time',
              'donor_checks': donor_checks, 'asset_checks': asset_checks}
    save(out/'summary.json', result)
    print(json.dumps(result), flush=True)
    if result['status'] != 'passed':
        raise RuntimeError('BE readiness failed; retain this attempt, no automatic retry')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute:
        parser.error('--execute required')
    with contextlib.ExitStack() as stack:
        for path in [HERE.parent/'xapian_experiment.lock', HERE/'workflow.lock']:
            lock = stack.enter_context(path.open('a'))
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(args.out.resolve())
