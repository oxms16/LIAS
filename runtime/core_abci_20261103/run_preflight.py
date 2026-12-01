"""One real-LC/real-BE integration check with explicitly scripted actuations.

Four policy outputs are shadow proposals, never policy-comparison results.
"""
import argparse
import contextlib
import fcntl
import importlib.util
import json
import math
import pickle
import re
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path
import numpy as np
from be_readiness import IMAGE, ASSETS, command, inspect, save, sha
from mechanisms import Signals, Decisions, partition, cpu_set

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'source_response_20261103_v2'
sys.path.insert(0, str(OLD))
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf

MODEL = Path('/data/yfqiao/exper/test_inter/RF/rf_models_fi_10/rf_model_xapian_1800_0,1,2_0xfc000_iso_pid.pkl')
RF_FEATURES = ['cpu_clk_unhalted.ref_xclk', 'ref-cycles', 'cpu-migrations',
               'dtlb_load_misses.walk_completed_2m_4m', 'page_walker_loads.dtlb_l2',
               'task-clock', 'cpu_clk_unhalted.ref_tsc', 'bus-cycles',
               'cpu_clk_unhalted.ref_xclk_any', 'cycle_activity.cycles_l1d_miss']


def load_base():
    if sha(OLD/'collector_base.py') != '5c3445df70a3fce5accd848625f2d66546cde94b24c52491086b402867be8576':
        raise RuntimeError('Frozen collector changed')
    spec = importlib.util.spec_from_file_location('frozen_collector', OLD/'collector_base.py')
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    base.stop_perf = stop_perf
    return base


def apply_resources(base, be, cores, ways, previous):
    """Only socket0 COS1/2 and this LC/owned BE; preserve nonoverlap in steps."""
    p = partition(cores, ways)
    d = inspect(be)
    if d['Config']['Labels'].get('lias.core_preflight') != base.owner:
        raise RuntimeError('BE ownership changed')
    if not d['State']['Running']:
        raise RuntimeError('BE completed before the planned live actuation check')
    cpu_updates = [('xapian', p['lc_cpus']), (be, p['be_cpus'])]
    if cores >= previous[0]:
        cpu_updates.reverse()  # remove BE cores before growing LC
    for n, cpus in cpu_updates:
        command(['docker', 'update', '--cpuset-cpus='+cpus, n])
    masks = [(1, p['lc_mask']), (2, p['be_mask'])]
    if ways >= previous[1]:
        masks.reverse()
    for cos, mask in masks:
        command(['sudo', '-n', 'pqos', '--iface=os', '-e', f'llc@0:{cos}={mask}'])
    for cos, cpus in [(1, p['lc_cpus']), (2, p['be_cpus'])]:
        command(['sudo', '-n', 'pqos', '--iface=os', '-a', f'llc:{cos}={cpus}'])
    verify_resources(p, be)
    return p


def verify_resources(p, be):
    if cpu_set(inspect('xapian')['HostConfig']['CpusetCpus']) != cpu_set(p['lc_cpus']) or cpu_set(inspect(be)['HostConfig']['CpusetCpus']) != cpu_set(p['be_cpus']):
        raise RuntimeError('CPU cpuset actuation failed')
    cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
    for cos, key in [(1, 'lc_cpus'), (2, 'be_cpus')]:
        for cpu in map(int, p[key].split(',')):
            if not re.search(rf'Core {cpu},[^\n]*=> COS{cos}\b', cat):
                raise RuntimeError('CAT core association actuation failed')
    first = cat.split('L3CA COS definitions for Socket 1:')[0]
    for cos, key in [(1, 'lc_mask'), (2, 'be_mask')]:
        match = re.search(rf'L3CA COS{cos} => MASK (0x[0-9a-f]+)', first)
        if not match or int(match[1], 16) != int(p[key], 16):
            raise RuntimeError('LLC mask actuation failed')


def run(out):
    base = load_base()
    out.mkdir(parents=True, exist_ok=False)
    (out/'captured').mkdir()
    backup = out/'original_app_files'
    backup.mkdir()
    old_protocol = json.loads((OLD/'protocol.json').read_text())
    p = {key: old_protocol[key] for key in ['eie_features', 'iie_features', 'auxiliary_events', 'input_root']}
    p.update({'role': 'one development integration check, not A/B/C/I performance evaluation',
              'version': 'core-real-BE-integration-preflight-v3',
              'qps': 600, 'requests': 54000, 'threads': 10, 'warmup_seconds': 25,
              'be_start_roi_seconds': 45, 'cpu_action_roi_seconds': 55,
              'llc_action_roi_seconds': 65, 'deadline_seconds': 240,
              'baseline': 'first20 valid ROI frames, frozen; no stable-window implementation claim',
              'ucl': 'author Fig10 raw abs-deviation window20, ddof0+1e-6, EWMA init first raw; only upper bound',
              'tau': 1.2660074623438902, 'tau_role': 'old independent threshold for shadow execution only; not new policy calibration',
              'actions': 'scripted actuator checks3cores/8ways->5/8->5/12; shadow proposals never applied',
              'budget': 'socket0:10cores20ways, LC/BE complementary; no global CAT reset',
              'RF_probe': '5.5s RF10-only during warmup, then EIE/IIE22-only; no simultaneous30 success claim. PreROI RF only feeds explicitly stale shadow proposals.',
              'quality': 'exit0,freshbinary,count delta<=9,>=90%validROI frames,baseline/UCL beforeBE,2live verified actions,BE normal finish,exact restoration'})
    save(out/'protocol.json', p)
    original = base.snapshot('xapian')
    cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
    mapping = {int(c): int(k) for c, k in re.findall(r'Core (\d+),[^\n]*=> COS(\d+)', cat) if int(c) < 10}
    first = cat.split('L3CA COS definitions for Socket 1:')[0]
    masks = {k: re.search(rf'L3CA COS{k} => MASK (0x[0-9a-f]+)', first)[1] for k in [1, 2]}
    if len(mapping) != 10 or original['cpuset'] != '0-2' or original['memory_limit'] != 16*1024**3 or base.app_pids('xapian'):
        raise RuntimeError('Unexpected original resources or active Xapian')
    if inspect('xapian')['HostConfig']['CpusetMems'] != '0':
        raise RuntimeError('Unexpected NUMA binding')
    donors = {n: inspect(n) for n in ['FM', 'SC']}
    for n in ['FM', 'SC', 'moses', 'img-dnn']:
        top = command(['docker', 'top', n, '-eo', 'pid,comm'])
        if any(c in top for c in ['freqmine', 'streamcluster', 'moses_integrat', 'img-dnn_integrat']):
            raise RuntimeError('Other benchmark already active')
    for f in base.FILES:
        command(['docker', 'cp', 'xapian:'+base.APP+'/'+f, str(backup/f)])
    assets = HERE/'assets'
    if any(not (assets/n).exists() or sha(assets/n) != h for n, (_, h) in ASSETS.items()):
        raise RuntimeError('Run BE readiness first; asset identity mismatch')
    with MODEL.open('rb') as f:
        model = pickle.load(f)
    if model.n_features_in_ != 10 or model.classes_.tolist() != [0, 1, 2, 3]:
        raise RuntimeError('Unexpected RF identity/shape')
    events = list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
    signal = Signals(p['eie_features'], p['iie_features'])
    shadow = {m: Decisions(m, p['tau']) for m in ['A', 'B', 'C', 'I']}
    owner = uuid.uuid4().hex
    base.owner = owner
    be = 'lias-core-check-'+owner[:16]
    created = be_started = False
    app = perf = pid = None
    rf_perf = None
    rf_rows = []
    rf_out = out/'rf_probe'
    rf_out.mkdir()
    last_rf = None
    roi = perf_start = exited = be_ready = ucl_ready = None
    failure = None
    errors, frames, reports, actions, memory = [], [], [], [], []
    be_final = None
    current = [3, 8]
    (out/'cat_before.txt').write_text(cat)
    save(out/'manifest.json', {'owner': owner, 'container': be, 'original': original,
         'source_sha256': {str(x): sha(x) for x in [Path(__file__), HERE/'mechanisms.py', HERE/'be_readiness.py',
            OLD/'collector_base.py', OLD/'perf_frames.py', OLD/'perf_lifecycle.py', OLD/'protocol.json', MODEL]},
         'rf_features_order': RF_FEATURES, 'rf_input': 'round raw scaled perf counts, as historical scheduler; no scaler; warmup-only diagnostic probe',
         'counter_events': events, 'counter_count': len(events)})
    start = time.monotonic()
    elapsed = lambda: time.monotonic()-start

    def consume(reader, handle):
        nonlocal ucl_ready
        for f in reader.poll():
            f['end_seconds'] = perf_start-start+f['perf_seconds']
            f['observed_seconds'] = elapsed()
            f['eligible_roi'] = roi is not None and f['end_seconds'] >= roi+1
            if f['eligible_roi']:
                obs = signal.update(f['rates'] if f['valid'] else None)
                f['signals'] = obs
                f['shadow_rf_source'] = 'separate preROI probe; not a live bottleneck classification'
                f['shadow_rf_age_seconds'] = f['end_seconds']-last_rf['end_seconds'] if last_rf else None
                f['shadow_only'] = {m: d.update(obs, last_rf['rf'] if last_rf else 0, *current) for m, d in shadow.items()}
                if obs.get('ucl_ready') and ucl_ready is None:
                    ucl_ready = f['end_seconds']
            f['resource_state_when_processed'] = partition(*current)
            frames.append(f)
            handle.write(json.dumps(f)+'\n'); handle.flush()

    try:
        initial = partition(3, 8)
        args = ['docker', 'create', '--pull', 'never', '--name', be, '--label', 'lias.core_preflight='+owner,
                '--network', 'none', '--cpuset-cpus', initial['be_cpus'], '--cpuset-mems', '0',
                '--memory', '8g', '--memory-swap', '8g', '--pids-limit', '256',
                '--mount', 'type=bind,src='+str(assets)+',dst=/lias-input,readonly', '--env', 'OMP_NUM_THREADS=20',
                '--workdir', '/tmp', IMAGE, '/lias-input/freqmine', '/tmp/webdocs_250k.dat', '11000']
        save(out/'be_launch.json', args)
        command(args); created = True
        command(['docker', 'cp', str(assets/'webdocs_250k.dat'), be+':/tmp/webdocs_250k.dat'], timeout=60)
        # Establish initial CAT without starting BE, on socket0 only.
        for cos, mask in [(2, initial['be_mask']), (1, initial['lc_mask'])]:
            command(['sudo', '-n', 'pqos', '--iface=os', '-e', f'llc@0:{cos}={mask}'])
        for cos, cpus in [(1, initial['lc_cpus']), (2, initial['be_cpus'])]:
            command(['sudo', '-n', 'pqos', '--iface=os', '-a', f'llc:{cos}={cpus}'])
        verify_resources(initial, be)
        command(['docker', 'exec', 'xapian', 'sh', '-c', 'printf "%s\\n" "$1" > "$2"', 'sh', '600', base.APP+'/RPS_NOW'])
        env = {'TBENCH_QPS': 600, 'TBENCH_MAXREQS': p['requests'], 'TBENCH_WARMUPREQS': 600*p['warmup_seconds'],
               'TBENCH_MINSLEEPNS': 100000, 'TBENCH_RANDSEED': 501, 'TBENCH_TERMS_FILE': p['input_root']+'/terms.in'}
        launch = ['docker', 'exec', '--workdir', base.APP]
        for key, value in env.items():
            launch += ['--env', f'{key}={value}']
        launch += ['xapian', base.APP+'/xapian_integrated', '-n', '10', '-d', p['input_root']+'/wiki', '-r', '1000000000']
        save(out/'application_launch.json', launch)
        with (out/'application.log').open('w') as al, (out/'perf_launcher.log').open('w') as pl, (out/'frames.jsonl').open('w') as fl:
            app = subprocess.Popen(launch, stdout=al, stderr=subprocess.STDOUT)
            while elapsed() < 15:
                matches = base.app_pids('xapian')
                if len(matches) == 1:
                    pid = matches[0]; break
                if app.poll() is not None:
                    raise RuntimeError('LC exited before PID identification')
                time.sleep(.1)
            if pid is None:
                raise RuntimeError('No unique LC PID')
            # A separate RF probe avoids accepting the low-runtime30-event trace.
            rf_start = time.monotonic()
            rf_perf = subprocess.Popen(['sudo', '-n', 'sh', '-c', 'printf "%s\\n" "$$" > "$1"; shift; exec "$@"', 'sh',
                str(rf_out/'perf.pid'), 'perf', 'stat', '-I', '1000', '-x', ';', '-e', ','.join(RF_FEATURES), '-p', str(pid), '-o', str(rf_out/'events.txt')], stdout=pl, stderr=subprocess.STDOUT)
            rf_reader = PerfFrames(rf_out/'events.txt', RF_FEATURES, 10.)
            while time.monotonic()-rf_start < 5.5:
                if app.poll() is not None or rf_perf.poll() is not None:
                    raise RuntimeError('LC/RF collector ended during warmup probe')
                rf_rows.extend(rf_reader.poll())
                time.sleep(.15)
            stop_perf(rf_perf, rf_out)
            rf_rows.extend(rf_reader.poll())
            for f in rf_rows:
                f['end_seconds'] = rf_start-start+f['perf_seconds']
                if f['valid']:
                    f['rf'] = int(model.predict(np.array([[round(f['events'][x]['count']) for x in RF_FEATURES]]))[0])
                    last_rf = f
            save(rf_out/'frames.json', rf_rows)
            if last_rf is None or sum(f['valid'] for f in rf_rows) < 3:
                raise RuntimeError('RF-only probe lacks3valid frames; no automatic retry')
            perf_start = time.monotonic()
            perf = subprocess.Popen(['sudo', '-n', 'sh', '-c', 'printf "%s\\n" "$$" > "$1"; shift; exec "$@"', 'sh',
                str(out/'perf.pid'), 'perf', 'stat', '-I', '1000', '-x', ';', '-e', ','.join(events), '-p', str(pid), '-o', str(out/'events.txt')], stdout=pl, stderr=subprocess.STDOUT)
            reader = PerfFrames(out/'events.txt', events, 10.)
            last = (backup/'latency_of_last_second.txt').read_text()
            while app.poll() is None:
                if elapsed() > p['deadline_seconds']:
                    raise TimeoutError('LC exceeded predeclared deadline')
                if perf.poll() is not None and app.poll() is None:
                    raise RuntimeError('Perf exited before LC')
                payload = command(['docker', 'exec', 'xapian', 'cat', base.APP+'/latency_of_last_second.txt'])
                if payload != last:
                    try:
                        report = {'observed_seconds': elapsed(), **base.parse_report(payload)}
                        reports.append(report)
                        if roi is None:
                            roi = elapsed()
                    except ValueError:
                        pass
                    last = payload
                consume(reader, fl)
                if roi is not None:
                    if not be_started and elapsed()-roi >= p['be_start_roi_seconds']:
                        if ucl_ready is None:
                            raise RuntimeError('Baseline/UCL not ready before planned BE')
                        before = elapsed(); command(['docker', 'start', be]); be_ready = elapsed(); be_started = True
                        save(out/'be_start.json', {'start_request_seconds': before, 'observed_seconds': be_ready})
                    for step, point in [([5, 8], p['cpu_action_roi_seconds']), ([5, 12], p['llc_action_roi_seconds'])]:
                        if elapsed()-roi >= point and current != step and len(actions) == (0 if step == [5, 8] else 1):
                            before = elapsed()
                            target = apply_resources(base, be, *step, current)
                            actions.append({'start_seconds': before, 'verified_seconds': elapsed(), 'from': current[:],
                                            'to': step[:], 'target': target, 'reason': 'scripted actuator readiness check, not measured-signal decision', 'verified': True})
                            current = step[:]
                    if be_started:
                        d = inspect(be)
                        if d['State']['OOMKilled']:
                            raise RuntimeError('BE OOM')
                        if d['State']['Running']:
                            try:
                                cgroup = Path('/sys/fs/cgroup')/next(x.split(':', 2)[2] for x in Path(f"/proc/{d['State']['Pid']}/cgroup").read_text().splitlines() if x.startswith('0::')).lstrip('/')/'memory.current'
                                memory.append({'seconds': elapsed(), 'bytes': int(cgroup.read_text())})
                            except (FileNotFoundError, ProcessLookupError, StopIteration):
                                pass
                time.sleep(.15)
            exited = elapsed()
            stop_perf(perf, out); consume(reader, fl)
            if app.returncode != 0:
                raise RuntimeError('Nonzero LC exit')
        # Let the single fixed BE task finish; retain drain separately from joint exposure.
        while be_started:
            d = inspect(be)
            if not d['State']['Running']:
                be_final = d['State']; break
            if elapsed() > p['deadline_seconds'] or elapsed()-be_ready > 180:
                raise TimeoutError('BE task exceeded bounded completion/drain deadline')
            time.sleep(.3)
        if not be_final or be_final['ExitCode'] != 0 or be_final['OOMKilled']:
            raise RuntimeError('BE task did not complete normally')
    except BaseException as exc:
        failure = {'type': type(exc).__name__, 'message': str(exc), 'stderr': getattr(exc, 'stderr', None)}
    finally:
        if created:
            try:
                d = inspect(be)
                if d['Config']['Labels'].get('lias.core_preflight') != owner:
                    raise RuntimeError('Refuse BE cleanup without ownership')
                save(out/'be_before_cleanup.json', d)
                if d['State']['Running']:
                    command(['docker', 'stop', '--time', '5', be], timeout=15)
                logs = subprocess.run(['docker', 'logs', be], check=True, text=True, capture_output=True)
                (out/'benchmark.log').write_text(logs.stdout+logs.stderr)
                command(['docker', 'rm', be])
            except BaseException as exc:
                errors.append('BE cleanup: '+str(exc))
        try:
            if pid is not None and pid in base.app_pids('xapian'):
                command(['sudo', '-n', 'kill', '-TERM', str(pid)])
                try:
                    app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in base.app_pids('xapian'):
                        command(['sudo', '-n', 'kill', '-KILL', str(pid)])
                    app.wait(timeout=5)
        except BaseException as exc:
            errors.append('LC cleanup: '+str(exc))
        try:
            stop_perf(perf, out)
        except BaseException as exc:
            errors.append('perf cleanup: '+str(exc))
        try:
            stop_perf(rf_perf, rf_out)
        except BaseException as exc:
            errors.append('RF perf cleanup: '+str(exc))
        for f in base.FILES:
            try:
                command(['docker', 'cp', 'xapian:'+base.APP+'/'+f, str(out/'captured'/f)])
            except BaseException as exc:
                errors.append('capture '+f+': '+str(exc))
        for f in base.FILES:
            try:
                command(['docker', 'cp', str(backup/f), 'xapian:'+base.APP+'/'+f])
            except BaseException as exc:
                errors.append('file restore '+f+': '+str(exc))
        try:
            command(['docker', 'update', '--cpuset-cpus='+original['cpuset'], 'xapian'])
        except BaseException as exc:
            errors.append('LC cpuset restore: '+str(exc))
        for cos, mask in masks.items():
            try:
                command(['sudo', '-n', 'pqos', '--iface=os', '-e', f'llc@0:{cos}={mask}'])
            except BaseException as exc:
                errors.append('mask restore: '+str(exc))
        for cos in sorted(set(mapping.values())):
            cpus = ','.join(str(c) for c, k in mapping.items() if k == cos)
            try:
                command(['sudo', '-n', 'pqos', '--iface=os', '-a', f'llc:{cos}={cpus}'])
            except BaseException as exc:
                errors.append('association restore: '+str(exc))
    save(out/'reports.json', reports)
    save(out/'actions.json', actions)
    save(out/'memory_samples.json', memory)
    binary = out/'captured/lats.bin'
    raw = np.fromfile(binary, dtype=np.uint64) if binary.exists() else np.array([], dtype=np.uint64)
    fresh = bool(raw.size) and raw.size % 3 == 0 and sha(binary) != sha(backup/'lats.bin')
    count = len(raw)//3 if fresh else 0
    active = [f for f in frames if f['eligible_roi'] and exited is not None and f['end_seconds'] <= exited-.5]
    valid = [f for f in active if f['valid']]
    slots = max(1, math.floor(exited-.5-(roi+1))) if exited is not None and roi is not None else 1
    coverage = min(1., len(valid)/slots)
    restored = {
        'files': {f: command(['docker', 'exec', 'xapian', 'sha256sum', base.APP+'/'+f]).split()[0] == sha(backup/f) for f in base.FILES},
        'LC_resources': base.snapshot('xapian') == original, 'cat': command(['sudo', '-n', 'pqos', '--iface=os', '-s']) == cat,
        'donors': all(inspect(n) == d for n, d in donors.items()), 'no_LC_process': not base.app_pids('xapian'),
        'no_owned_BE': not command(['docker', 'ps', '-aq', '--filter', 'label=lias.core_preflight='+owner]).strip(),
    }
    restoration_ok = all(restored['files'].values()) and all(v for k, v in restored.items() if k != 'files')
    checks = {'driver': failure is None, 'cleanup': not errors, 'LC_exit0': app is not None and app.returncode == 0,
              'perf_normal_stop': perf is not None and perf.returncode in [0, 130, -2],
              'RF_separate_probe_valid': len(rf_rows) >= 3 and sum(f['valid'] for f in rf_rows)/len(rf_rows) >= .9,
              'fresh_3column_binary': fresh,
              'count_within_predeclared9': abs(count-p['requests']) <= 9,
              'valid_counter_fraction': coverage >= .9, 'enough_reports': len(reports) >= 60,
              'signals_ready_before_BE': ucl_ready is not None and be_ready is not None and ucl_ready < be_ready,
              'two_live_actions_verified': len(actions) == 2 and all(a['verified'] for a in actions),
              'BE_normal_exit': be_final is not None and be_final['ExitCode'] == 0 and not be_final['OOMKilled'],
              'restored': restoration_ok}
    result = {'status': 'passed' if all(checks.values()) else 'failed', 'checks': checks, 'failure': failure,
              'cleanup_errors': errors, 'restoration': restored, 'requests': count, 'expected_requests': p['requests'],
              'latency_sha256': sha(binary) if binary.exists() else None, 'ROI_seconds': roi, 'LC_exit_seconds': exited,
              'BE_start_seconds': be_ready, 'BE_final_state': be_final, 'UCL_ready_seconds': ucl_ready,
              'valid_counter_frames': len(valid), 'expected_counter_slots': slots, 'counter_coverage': coverage,
              'counter_count': len(events), 'RF_separate_probe_frames': len(rf_rows), 'RF_separate_valid_frames': sum(f['valid'] for f in rf_rows),
              'rf_histogram': dict(Counter(f['rf'] for f in rf_rows if 'rf' in f)),
              'sampled_memory_max_lower_bound_bytes': max((m['bytes'] for m in memory), default=None),
              'pooled_p99_ms': float(np.percentile(raw.reshape(-1, 3)[:, 2], 99)/1e6) if count else None,
              'report_count': len(reports), 'actions': actions,
              'scope': 'scripted actuation integration check, real LC and single native BE with drain; no policy benefit conclusion'}
    save(out/'summary.json', result)
    print(json.dumps(result), flush=True)
    if result['status'] != 'passed':
        raise RuntimeError('Preflight failed; preserve attempt and stop without automatic retry')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    if not args.execute:
        parser.error('--execute required')
    with contextlib.ExitStack() as stack:
        for p in [HERE.parent/'xapian_experiment.lock', HERE/'workflow.lock', OLD/'workflow.lock']:
            lock = stack.enter_context(p.open('a'))
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB)
        run(args.out.resolve())
