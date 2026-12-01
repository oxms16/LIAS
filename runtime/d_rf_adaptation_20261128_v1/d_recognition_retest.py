"""Independent held-out four-class RF trials; the qualified collector is unchanged.

CLI: --source PACKAGE --input d36_input.json --out NEW --phase technical|evaluation
     [--qualification TECHNICAL/technical_qualification.json]
Each worker reuses engine.run_case in raw-only selection mode. Only its independent
input driver is adapted to create/observe/stop the declared external pressure.
"""
import argparse
import copy
import hashlib
import json
import math
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

APPS = {'login': (2000, 3, 8, 10), 'masstree': (1800, 2, 4, 4),
        'specjbb': (8000, 2, 6, 5)}
LABELS = {'none': 0, 'cpu': 1, 'cache': 2, 'memory': 3}
SEEDS = [7401, 7403, 7405]
IMAGE = 'sha256:49ff579f8e5640018a246f2066cacbbf07a6a4389ee4e63bf4bb33cc3ef806f4'
PRESSURES = {
    'none': None,
    'cpu': {'cpuset': '0-2', 'arguments': ['--cpu', '3', '--cpu-method', 'int64', '--cpu-load', '100']},
    'cache': {'cpuset': '6-9', 'arguments': ['--cache', '1', '--cache-size', '16M']},
    'memory': {'cpuset': '6-9', 'arguments': ['--vm', '2', '--vm-bytes', '512M', '--vm-keep', '--vm-method', 'write64']},
}
PRESSURE_ORIGIN = {
    'root': '/home/zhaoanbang/lias_revision/moving_ref_rf_bic_20261123',
    'files': {'integration_protocol.json': '19d109eaab3d8a9d2f483f486c0ca1313f30d394bab7603e8e5bbf571fb79b36',
              'pressure.py': '542de8360227443fc436ffcc3bd2bb86ff3c7a183a837b7223600574cb8f71bb'},
}
PROTOCOL = {'duration_seconds': 120, 'warmup_seconds': 15, 'pressure_start': 30,
            'pressure_stop': 90, 'guard_seconds': 10, 'scoring_window_seconds': 35,
            'scored_inputs': 30, 'maximum_interval_error_seconds': .05,
            'minimum_event_runtime_percent': 10, 'minimum_monitor_coverage': .9,
            'cache_pressure_COS': 3, 'cache_pressure_mask': '0xff000',
            'pressure_image': IMAGE, 'pressure_origin': PRESSURE_ORIGIN,
            'label_semantics': 'Declared external pressure, irrespective of LC self-overload',
            'input_scope': 'Original ten RF features; simultaneous physical 1s raw counts; no alarm gate',
            'accuracy_failure_is_result': True}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, value):
    path = Path(path)
    tmp = path.with_name(path.name + '.writing')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    tmp.replace(path)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_rows(applications, model_metadata):
    """Return the 36 predeclared independent evaluation units, without hardware I/O."""
    rows = []
    for name, (qps, cores, ways, threads) in APPS.items():
        app, meta = copy.deepcopy(applications[name]), model_metadata[name]
        assert (app['cores'], app['ways'], app['threads']) == (cores, ways, threads)
        features = meta['RF_features']
        assert len(features) == len(set(features)) == 10
        for seed in SEEDS:
            for external, label in LABELS.items():
                case = {'id': f'D_{name}_{external}_s{seed}', 'stage': 'selection',
                        'application': name, 'seed': seed, 'variant': 'D_' + external,
                        'BE': None, 'qps_trace': [[0, qps]], 'end_seconds': 120,
                        'warmup_seconds': 15, 'deadline_seconds': 600,
                        'be_deadline_seconds': 600, 'expected_requests': qps * 120,
                        'events': [] if external == 'none' else [
                            {'kind': 'pressure_start', 'seconds': 30},
                            {'kind': 'pressure_stop', 'seconds': 90}],
                        'selection_events': list(features),
                        'selection_role': 'Independent_frozen_RF_evaluation_not_PC_selection_or_tau',
                        'external': external, 'ground_truth': label,
                        'pressure_spec': copy.deepcopy(PRESSURES[external]),
                        'D_protocol': copy.deepcopy(PROTOCOL),
                        'RF_model_sha256': meta['model_sha256']}
                rows.append({'case': case, 'application': app, 'tau0': None, 'input_blockers': []})
    for n, row in enumerate(rows):
        row['case'].update(ordinal=n + 1, planned=len(rows))
    return rows


def technical_rows(rows):
    seen, result = set(), []
    for row in rows:
        key = (row['case']['application'], row['case']['external'])
        if key in seen:
            continue
        seen.add(key)
        item = copy.deepcopy(row)
        item['case'].update(seed=7451, id=f'D_technical_{key[0]}_{key[1]}_s7451')
        result.append(item)
    for n, row in enumerate(result):
        row['case'].update(ordinal=n + 1, planned=len(result))
    return result


def fingerprint(row):
    case = {k: v for k, v in row['case'].items() if k not in ('id', 'seed', 'ordinal', 'planned')}
    return hashlib.sha256(json.dumps({'case': case, 'application': row['application'],
                                     'tau0': row['tau0']}, sort_keys=True).encode()).hexdigest()


def recovery_allowed(code, retries, base_reason, pressure_restoration, pmu_restored):
    """Only previously qualified engineering faults can repeat an identical input."""
    return (code == 1 and retries < 2 and pmu_restored
            and base_reason in ('owned_perf_process_exit', 'transient_docker_read_failure',
                                'transient_report_read_timeout')
            and pressure_restoration.get('passed') is True
            and not pressure_restoration.get('errors'))


def select_frames(frames, roi, ready, stop, external):
    """The window and first-N rule are independent of every RF prediction."""
    start = (roi + PROTOCOL['pressure_start'] if external == 'none' else ready)
    if start is None:
        raise ValueError('No physical pressure-ready witness')
    begin = start + PROTOCOL['guard_seconds']
    end = begin + PROTOCOL['scoring_window_seconds']
    if external != 'none' and (stop is None or stop < end):
        raise ValueError('Pressure did not remain live throughout the declared scoring window')
    selected = [f for f in frames if f['kind'] == 'main' and f['eligible_roi']
                and not f.get('suppress_detector', False) and f['valid'] and f['full_interval']
                and abs(f['interval_seconds'] - 1) <= PROTOCOL['maximum_interval_error_seconds']
                and f['begin_seconds'] >= begin and f['end_seconds'] <= end]
    selected.sort(key=lambda f: (f['begin_seconds'], f['stream_frame_id']))
    if len(selected) < PROTOCOL['scored_inputs']:
        raise ValueError(f'Only {len(selected)} valid 1s inputs in the fixed 35s window; require 30')
    return selected[:PROTOCOL['scored_inputs']], {'begin_seconds': begin, 'end_seconds': end,
            'available_valid_inputs': len(selected), 'rule': 'First 30 complete valid inputs, no prediction-dependent filtering'}


def metrics(truth, predictions):
    assert len(truth) == len(predictions) and all(v in range(4) for v in truth + predictions)
    confusion = [[0] * 4 for _ in range(4)]
    for y, p in zip(truth, predictions):
        confusion[y][p] += 1
    per_class = []
    for k in range(4):
        support = sum(confusion[k])
        predicted = sum(row[k] for row in confusion)
        tp = confusion[k][k]
        precision, recall = tp / predicted if predicted else 0., tp / support if support else 0.
        per_class.append({'label': k, 'name': list(LABELS)[k], 'support': support,
                          'precision': precision, 'recall': recall,
                          'F1': 2 * precision * recall / (precision + recall) if precision + recall else 0.})
    return {'confusion_matrix': confusion, 'labels': list(LABELS), 'per_class': per_class,
            'accuracy': sum(confusion[k][k] for k in range(4)) / len(truth) if truth else None,
            'macro_F1': sum(v['F1'] for v in per_class) / 4,
            'balanced_accuracy': sum(v['recall'] for v in per_class) / 4,
            'macro_scope': 'All four declared classes; missing-class recall/F1 is zero'}


class PressureDriver:
    """Owned pressure cleanup precedes engine.Resources.restore, including COS3."""
    def __init__(self, case, app, be, reports, origin, out):
        assert be is None
        self.case, self.reports, self.origin, self.out = case, reports, origin, out
        self.events, self.error, self.ready, self.stopped = [], None, None, None
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.owner = uuid.uuid4().hex
        self.name = 'lias-d-pressure-' + self.owner[:16]
        self.created = self.creation_attempted = self.active = self.cos3_touched = self.finished = False
        self.cos3_mask, self.witness, self.last_check = None, None, 0.
        self.cleanup_error = None

    def elapsed(self):
        return time.monotonic() - self.origin

    def prepare(self):
        from common import command
        settings = self.case['pressure_spec']
        if settings is None:
            return
        assert settings == PRESSURES[self.case['external']]
        cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
        socket = cat.split('L3CA COS definitions for Socket 1:')[0]
        self.cos3_mask = re.search(r'L3CA COS3 => MASK (0x[0-9a-f]+)', socket)[1]
        save(self.out / 'pressure_original_CAT.json', {'CAT': cat, 'COS3_mask': self.cos3_mask})
        args = ['docker', 'create', '--pull', 'never', '--name', self.name,
                '--label', 'lias.typed_pressure=' + self.owner, '--network', 'none',
                '--cpuset-cpus=' + settings['cpuset'], '--cpuset-mems=0', '--memory=2g',
                '--memory-swap=2g', '--pids-limit=64', IMAGE, *settings['arguments'],
                '--no-rand-seed', '--timeout', '660s', '--metrics-brief']
        save(self.out / 'stress_launch.json', {'command': args, 'owner': self.owner,
             'container': self.name, 'source': PRESSURE_ORIGIN})
        self.creation_attempted = True
        command(args)
        self.created = True

    def start(self):
        from common import command, inspect
        from backend import PerfSession
        before = self.elapsed()
        command(['docker', 'start', self.name])
        marker = {'cpu': 'stress-ng-cpu', 'cache': 'stress-ng-cache', 'memory': 'stress-ng-vm'}[self.case['external']]
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            info = inspect(self.name)
            if not info['State']['Running'] or info['State']['OOMKilled']:
                raise RuntimeError('Pressure failed during start')
            top = command(['docker', 'top', self.name, '-eo', 'pid,comm'])
            pids = [int(line.split()[0]) for line in top.splitlines()[1:] if marker in line]
            if pids:
                if self.case['external'] == 'cache':
                    all_pids = [int(line.split()[0]) for line in top.splitlines()[1:] if line.split()[0].isdigit()]
                    self.cos3_touched = True
                    command(['sudo', '-n', 'pqos', '--iface=os', '-e', 'llc@0:3=' + PROTOCOL['cache_pressure_mask']])
                    command(['sudo', '-n', 'pqos', '--iface=os', '-a', 'pid:3=' + ','.join(map(str, all_pids))])
                    save(self.out / 'pressure_PID_COS3.json', {'pids': all_pids, 'mask': PROTOCOL['cache_pressure_mask'],
                                                            'seconds': self.elapsed()})
                self.ready, self.active, self.last_check = self.elapsed(), True, time.monotonic()
                cat = command(['sudo', '-n', 'pqos', '--iface=os', '-s'])
                save(self.out / 'stress_ready.json', {'seconds': self.ready, 'start_seconds': before,
                     'top': top, 'inspect': info, 'CAT': cat,
                     'scope': 'Live worker and placement witness; not exact first hardware-contention instant'})
                if self.case['external'] != 'cpu':
                    self.witness = PerfSession(self.out, 0, 'pressure', ['cache-references', 'cache-misses'],
                                               ','.join(map(str, pids)), self.origin)
                return
            time.sleep(.05)
        raise TimeoutError('No live pressure worker')

    def stop_pressure(self, planned):
        from common import command, inspect
        info = inspect(self.name)
        assert info['Config']['Labels'].get('lias.typed_pressure') == self.owner
        if planned and (not info['State']['Running'] or info['State']['OOMKilled']):
            raise RuntimeError('Pressure died before the predeclared stop')
        save(self.out / 'stress_before_planned_stop.json', info)
        self.active = False
        if info['State']['Running']:
            command(['docker', 'stop', '--time', '8', self.name], timeout=20)
        self.stopped = self.elapsed()
        save(self.out / 'stress_stop.json', {'seconds': self.stopped, 'planned': planned, 'inspect': inspect(self.name)})

    def check_alive(self):
        if not self.active or time.monotonic() - self.last_check < 2:
            return
        from common import inspect
        info = inspect(self.name)
        self.last_check = time.monotonic()
        if not info['State']['Running'] or info['State']['OOMKilled']:
            raise RuntimeError('Pressure died before the planned stop')
        if self.witness and self.witness.process.poll() is not None:
            raise RuntimeError('Pressure PMU witness exited early')

    def run(self):
        try:
            self.prepare()
            pending = list(self.case['events'])
            while not self.stop_event.wait(.02):
                self.check_alive()
                roi = self.reports.roi
                if not pending or roi is None or self.elapsed() - roi < pending[0]['seconds']:
                    continue
                event = pending.pop(0)
                before = self.elapsed()
                if event['kind'] == 'pressure_start':
                    self.start()
                elif event['kind'] == 'pressure_stop':
                    self.stop_pressure(planned=True)
                else:
                    raise ValueError('Unexpected input event ' + str(event))
                self.events.append({**event, 'start_seconds': before, 'observed_seconds': self.elapsed()})
                save(self.out / 'driver_events.json', self.events)
        except BaseException as exc:
            self.error = repr(exc)

    def stop(self):
        if self.finished:
            if self.cleanup_error:
                raise RuntimeError(self.cleanup_error)
            return
        self.stop_event.set()
        self.thread.join(timeout=35)
        if self.thread.is_alive():
            raise RuntimeError('Pressure input thread did not stop; cleanup cannot race it')
        errors = []
        from common import command, inspect
        try:
            if self.creation_attempted:
                lookup = subprocess.run(['docker', 'inspect', self.name], capture_output=True, text=True)
                if lookup.returncode == 0:
                    info = json.loads(lookup.stdout)[0]
                    assert info['Config']['Labels'].get('lias.typed_pressure') == self.owner
                    if info['State']['Running']:
                        self.stop_pressure(planned=False)
                    final = inspect(self.name)
                    save(self.out / 'stress_after_stop.json', final)
                    log = subprocess.run(['docker', 'logs', self.name], capture_output=True, text=True, check=True)
                    (self.out / 'stress.log').write_text(log.stdout + log.stderr)
                    command(['docker', 'rm', self.name])
                elif self.created:
                    raise RuntimeError('Owned pressure disappeared before cleanup')
        except BaseException as exc:
            errors.append('pressure: ' + repr(exc))
        try:
            if self.witness:
                rows = self.witness.stop()
                # PerfFrames retains all intervals until stop; no interim poll consumes them.
                save(self.out / 'pressure_frames.json', rows)
                save(self.out / 'pressure_session.json', self.witness.record())
        except BaseException as exc:
            errors.append('witness: ' + repr(exc))
        try:
            if self.cos3_touched:
                command(['sudo', '-n', 'pqos', '--iface=os', '-e', 'llc@0:3=' + self.cos3_mask])
            after = command(['sudo', '-n', 'pqos', '--iface=os', '-s']) if self.cos3_mask is not None else None
            if after is not None:
                before = read(self.out / 'pressure_original_CAT.json')['CAT']
                assert before == after, 'Pressure cleanup must restore CAT before LC restoration'
            assert not command(['docker', 'ps', '-aq', '--filter', 'label=lias.typed_pressure=' + self.owner]).strip()
        except BaseException as exc:
            errors.append('CAT_or_container_restore: ' + repr(exc))
        save(self.out / 'pressure_restoration.json', {'passed': not errors, 'errors': errors,
             'ready_seconds': self.ready, 'stopped_seconds': self.stopped, 'external': self.case['external']})
        self.finished, self.cleanup_error = True, '; '.join(errors) if errors else None
        if self.cleanup_error:
            raise RuntimeError(self.cleanup_error)


def identity(source):
    from run import source_identity
    return {'base_source_identity': source_identity(), 'D_code_sha256': sha(Path(__file__)),
            'pressure_origin': PRESSURE_ORIGIN}


def validate_assets(source, rows):
    from common import command
    applications = read(source / 'applications.json')
    for name in {r['case']['application'] for r in rows}:
        meta = read(source / 'models' / name / 'model_identity.json')
        assert sha(source / 'models' / name / 'RF_candidate.joblib') == meta['model_sha256']
        assert sha(source / 'models' / name / 'rf_arrays.npz') == meta['RF_arrays_sha256']
        for r in [v for v in rows if v['case']['application'] == name]:
            c = r['case']
            assert r['application'] == applications[name]
            assert c['selection_events'] == meta['RF_features'] and len(c['selection_events']) == 10
            assert c['RF_model_sha256'] == meta['model_sha256']
            assert c['D_protocol'] == PROTOCOL and c['pressure_spec'] == PRESSURES[c['external']]
            assert c['ground_truth'] == LABELS[c['external']] and not c['BE']
            qps, cores, ways, threads = APPS[name]
            assert c['qps_trace'] == [[0, qps]] and c['expected_requests'] == qps * 120
            assert (r['application']['cores'], r['application']['ways'], r['application']['threads']) == (cores, ways, threads)
    assert command(['docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE]).strip() == IMAGE
    for name, digest in PRESSURE_ORIGIN['files'].items():
        assert sha(Path(PRESSURE_ORIGIN['root']) / name) == digest


def score_case(source, folder):
    import joblib
    import numpy as np
    from rf_inference import FrozenRF
    from perf_frames import PerfFrames
    summary = read(folder / 'summary.json')
    assert summary['status'] == 'passed' and read(folder / 'audit.json')['passed']
    c = summary['case']
    restoration = read(folder / 'pressure_restoration.json')
    assert restoration['passed']
    if c['external'] != 'none':
        ready = read(folder / 'stress_ready.json')
        stop = read(folder / 'stress_stop.json')
        assert stop['planned'] and not stop['inspect']['State']['OOMKilled']
        assert ready['inspect']['HostConfig']['CpusetCpus'] == c['pressure_spec']['cpuset']
        if c['external'] == 'cache':
            cat = ready['CAT'].split('L3CA COS definitions for Socket 1:')[0]
            masks = {k: int(re.search(rf'L3CA COS{k} => MASK (0x[0-9a-f]+)', cat)[1], 16) for k in (1, 3)}
            assert masks[1] & masks[3] == masks[1], 'Cache pressure must overlap the LC LLC allocation'
        if c['external'] != 'cpu':
            session = read(folder / 'pressure_session.json')
            raw = PerfFrames(folder / session['folder'] / 'events.txt', session['events'], 10.).poll()
            assert raw and any(f['valid'] and f['events']['cache-references']['count'] > 0 for f in raw)
    else:
        ready = stop = None
    frames = [json.loads(line) for line in (folder / 'frames.jsonl').read_text().splitlines()]
    selected, window = select_frames(frames, summary['ROI_seconds'], ready['seconds'] if ready else None,
                                     stop['seconds'] if stop else None, c['external'])
    meta = read(source / 'models' / c['application'] / 'model_identity.json')
    features = meta['RF_features']
    x = [[round(f['events'][p]['count']) for p in features] for f in selected]
    model = joblib.load(source / 'models' / c['application'] / 'RF_candidate.joblib')
    assert model.classes_.tolist() == [0, 1, 2, 3]
    y, proba, _ = FrozenRF(source / 'models' / c['application'] / 'rf_arrays.npz').infer(x)
    assert np.array_equal(y, model.predict(x))
    assert np.allclose(proba, model.predict_proba(x), rtol=1e-12, atol=1e-12)
    result = {'passed': True, 'case': c['id'], 'application': c['application'], 'seed': c['seed'],
              'external': c['external'], 'ground_truth': c['ground_truth'], 'window': window,
              'feature_order': features, 'model_sha256': meta['model_sha256'],
              'original_sklearn_equivalent': True, 'scored_inputs': len(x),
              'samples': [{'stream_frame_id': f['stream_frame_id'], 'begin_seconds': f['begin_seconds'],
                 'end_seconds': f['end_seconds'], 'input': vector, 'prediction': int(p), 'probabilities': prob.tolist()}
                 for f, vector, p, prob in zip(selected, x, y, proba)],
              'metrics': metrics([c['ground_truth']] * len(y), y.astype(int).tolist()),
              'raw_summary_sha256': sha(folder / 'summary.json'), 'raw_audit_sha256': sha(folder / 'audit.json'),
              'replication_unit': 'One physical run; its consecutive input frames are not independent repeats'}
    save(folder / 'D_result.json', result)
    return result


def worker(source, input_file, folder):
    import engine
    from audit import audit_case
    from run import source_identity
    def stop(signum, frame):
        raise KeyboardInterrupt('Owned D worker cancellation requested')
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    row = read(input_file)
    validate_assets(source, [row])
    original_driver = engine.InputDriver
    engine.InputDriver = PressureDriver
    try:
        summary = engine.run_case(folder, row['case'], row['application'], None, source_identity())
    finally:
        engine.InputDriver = original_driver
    if summary['status'] != 'passed':
        return 1
    audit_case(folder)
    try:
        score_case(source, folder)
    except BaseException as exc:
        save(folder / 'D_quality_failure.json', {'passed': False, 'failure': repr(exc), 'traceback': traceback.format_exc(),
             'original_raw_record_preserved': True, 'policy': 'No new window, changed seed or accuracy-based retry'})
        return 2
    return 0


def aggregate(out, mapping):
    runs = [read(out / relative / 'D_result.json') for relative in mapping.values()]
    applications = {}
    for app in APPS:
        selected = [r for r in runs if r['application'] == app]
        truth = [r['ground_truth'] for r in selected for _ in r['samples']]
        predictions = [s['prediction'] for r in selected for s in r['samples']]
        applications[app] = {'physical_runs': len(selected), 'scored_inputs': len(truth),
                             **metrics(truth, predictions)}
    save(out / 'D_summary.json', {'applications': applications,
         'runs': [{k: v for k, v in r.items() if k != 'samples'} for r in runs],
         'scope': 'Frozen original-model held-out four-class recognition; no model selection on evaluation',
         'replication_unit': 'Physical run; per-app point estimates pool correlated consecutive frames descriptively'})


def execute(source, rows, out, phase, qualification=None):
    import fcntl
    from run import idle, readonly_preflight
    from supervise import recovery_reason
    source, out = Path(source).resolve(), Path(out).resolve()
    if out.exists():
        raise FileExistsError('Preserve prior D attempts: output root must be new')
    assert phase in ('technical', 'evaluation')
    if phase == 'technical':
        rows = technical_rows(rows)
    assert rows and len({r['case']['id'] for r in rows}) == len(rows)
    assert all(not r['input_blockers'] for r in rows)
    frozen = identity(source)
    q = read(qualification) if qualification else {}
    if phase == 'evaluation':
        assert q.get('passed') and q['source_identity'] == frozen
        assert {fingerprint(r) for r in rows} <= set(q['input_fingerprints'])
    out.mkdir(parents=True)
    save(out / 'resolved_plan.json', {'rows': rows, 'phase': phase, 'source_identity': frozen})
    completed, failed_attempts = {}, []
    current = None
    def state(status, **extra):
        save(out / 'status.json', {'state': status, 'phase': 'D_' + phase,
             'observed_utc': datetime.now(timezone.utc).isoformat(), 'inspection_seconds': 3600,
             'completed': len(completed), 'planned': len(rows), **extra})
    with Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        idle()
        validate_assets(source, rows)
        preflight = readonly_preflight(rows)
        assert preflight['passed'], preflight['blockers']
        save(out / 'preflight.json', preflight)
        if phase == 'evaluation':
            assert preflight == q['preflight'], 'Physical executable/container assets changed after qualification'
        pmu = Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms')
        original = pmu.read_text().strip()
        save(out / 'pmu_original.json', {'value': original})
        failure = None
        try:
            subprocess.run(['sudo', '-n', 'tee', str(pmu)], input='1\n', text=True, capture_output=True, check=True)
            assert pmu.read_text().strip() == '1'
            for row in rows:
                assert identity(source) == frozen, 'Source or model changed during D batch'
                cid = row['case']['id']
                inp = out / (cid + '.input.json')
                save(inp, row)
                attempt = 0
                while True:
                    folder = out / (cid if attempt == 0 else cid + f'_attempt{attempt + 1:02d}')
                    with (out / (folder.name + '.worker.log')).open('w') as log:
                        current = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--source', str(source),
                             '--action', 'worker', '--input', str(inp), '--out', str(folder)], stdout=log, stderr=subprocess.STDOUT)
                        while True:
                            state('running', active=cid, pid=current.pid, attempt=attempt + 1,
                                  attempt_folder=folder.name)
                            try:
                                code = current.wait(timeout=3600)
                                break
                            except subprocess.TimeoutExpired:
                                continue
                    if code == 0:
                        break
                    # A failed attempt is restored and checked before any recovery.
                    subprocess.run(['sudo', '-n', 'tee', str(pmu)], input=original + '\n', text=True,
                                   capture_output=True, check=True)
                    restored = pmu.read_text().strip() == original
                    lc = read(folder / 'restoration.json') if (folder / 'restoration.json').exists() else {}
                    pressure = read(folder / 'pressure_restoration.json') if (folder / 'pressure_restoration.json').exists() else {}
                    summary = read(folder / 'summary.json') if (folder / 'summary.json').exists() else {}
                    reason = recovery_reason(summary, lc, {'pmu_restored': restored})
                    evidence = {'case': cid, 'folder': folder.name, 'attempt': attempt + 1,
                                'worker_returncode': code, 'engineering_reason': reason,
                                'pmu_restored': restored, 'pmu_value': pmu.read_text().strip(),
                                'LC_restoration': lc, 'pressure_restoration': pressure,
                                'failure': summary.get('failure'), 'input_sha256': sha(inp)}
                    save(out / (folder.name + '.attempt_exit.json'), evidence)
                    failed_attempts.append(evidence)
                    save(out / 'failed_attempts.json', failed_attempts)
                    if not recovery_allowed(code, attempt, reason, pressure, restored):
                        raise RuntimeError(f'D worker/quality failed: {cid}; exit {code}; safe recovery unavailable')
                    idle()
                    assert identity(source) == frozen, 'Source/model identity changed after failed attempt'
                    assert read(inp) == row, 'Input or seed changed after failed attempt'
                    attempt += 1
                    state('engineering_recovery', active=cid, attempt=attempt + 1, reason=reason,
                          preserved_attempt=folder.name, identical_seed_and_input=True)
                    subprocess.run(['sudo', '-n', 'tee', str(pmu)], input='1\n', text=True, capture_output=True, check=True)
                    assert pmu.read_text().strip() == '1'
                result = read(folder / 'D_result.json')
                assert result['passed'] and read(folder / 'audit.json')['passed']
                completed[cid] = folder.name
                save(out / 'completed_cases.json', completed)
                save(out / 'completed.json', list(completed))
                aggregate(out, completed)
        except BaseException as exc:
            failure = repr(exc)
            if current is not None and current.poll() is None:
                current.send_signal(signal.SIGINT)
                current.wait()
            state('needs_attention', failure=failure, traceback=traceback.format_exc())
            raise
        finally:
            subprocess.run(['sudo', '-n', 'tee', str(pmu)], input=original + '\n', text=True, capture_output=True, check=True)
            restored = pmu.read_text().strip() == original
            save(out / 'exit.json', {'complete': len(completed) == len(rows) and failure is None,
                 'completed': len(completed), 'planned': len(rows), 'failure': failure, 'pmu_restored': restored})
            assert restored
    if phase == 'technical':
        save(out / 'technical_qualification.json', {'passed': True, 'source_identity': frozen,
             'input_fingerprints': sorted({fingerprint(r) for r in rows}),
             'qualified_components': [[r['case']['application'], r['case']['external']] for r in rows],
             'preflight': preflight, 'runs': list(completed), 'run_folders': completed,
             'classification_accuracy_is_not_a_gate': True})
    state('complete')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--phase', choices=['technical', 'evaluation'], default='technical')
    parser.add_argument('--qualification', type=Path)
    parser.add_argument('--action', choices=['batch', 'worker'], default='batch')
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source))
    return worker(source, args.input.resolve(), args.out.resolve()) if args.action == 'worker' else execute(
        source, read(args.input)['rows'], args.out, args.phase, args.qualification)


if __name__ == '__main__':
    raise SystemExit(main())
