"""Plan, inspect readiness, qualify, and run remaining experiments explicitly."""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from common import HERE, command, feature_identity, read, save, sha, verify_vendor
from design import cases, expected_requests


def source_identity():
    return {p.relative_to(HERE).as_posix(): sha(p) for p in sorted(HERE.rglob('*'))
        if p.is_file() and '__pycache__' not in p.parts and
        (p.parent == HERE and p.suffix in ('.py', '.c', '.sh') or 'vendor' in p.relative_to(HERE).parts or
         'models' in p.relative_to(HERE).parts or p.name in ('applications.json', 'vendor_identity.json',
                                                           'selection_config.json', 'login_candidate_events.txt'))}


def resolve(case, apps, registry):
    case, spec = copy.deepcopy(case), copy.deepcopy(apps[case['application']])
    profiles = registry.get('profiles', {})
    profile = profiles.get(case['application'], {})
    errors = []
    tau = spec['initial_tau']
    if case['stage'] in ('C', 'profile') and not spec['iie_features']:
        errors.append('Missing original IIE PC selection: ' + case['application'])
    if case['stage'] in ('B', 'C'):
        if not profile.get('qualified') or profile.get('feature_identity') != feature_identity(spec):
            errors.append('Missing matching independently qualified fixed-resource profile: ' + case['application'])
        elif case['stage'] == 'C':
            if profile.get('tau') is None:
                errors.append('IIE evaluation cannot use an EIE-only baseline qualification as tau')
            if profile['reference_qps'] != case['qps_trace'][0][1]:
                errors.append('Calibration reference QPS differs from the evaluation protocol')
            tau = profile['tau']
        else:
            safe = [q for q in profile['safe_qps'] if q <= spec['original_eie_qps']]
            if not safe:
                errors.append('No independently qualified EIE baseline at/below original request rate')
            else:
                qps = max(safe)
                case['qps_trace'] = [[0, qps]]
                case['expected_requests'] = expected_requests(case['qps_trace'], case['end_seconds'])
                case['independent_baseline_qps'] = qps
    if case['stage'] in ('profile', 'baseline'):
        tau = None
    return case, spec, tau, errors


def plan(stages, apps, registry):
    specifications = read(HERE / 'applications.json')
    rows = []
    for case in cases(stages, apps):
        resolved, spec, tau, blockers = resolve(case, specifications, registry)
        rows.append({'case': resolved, 'application': spec, 'tau0': tau, 'input_blockers': blockers})
    return rows


def idle():
    specifications = read(HERE / 'applications.json')
    from backend import Application
    active = {name: Application(spec, '').pids() for name, spec in specifications.items()}
    for label in ['lias.core_control', 'lias.typed_pressure', 'lias.paper_remaining']:
        names = command(['docker', 'ps', '-aq', '--filter', 'label=' + label]).strip()
        if names:
            raise RuntimeError('Existing owned benchmark/pressure container: ' + names)
    if any(active.values()):
        raise RuntimeError('A benchmark is already active: ' + str(active))


def readonly_preflight(rows):
    from backend import ASSETS, Application, IMAGE, inspect
    blockers = sorted({error for row in rows for error in row['input_blockers']})
    try:
        numpy_version = command([sys.executable, '-c', 'import numpy; print(numpy.__version__)']).strip()
    except Exception:
        numpy_version = None
        blockers.append('Selected Python lacks NumPy; use the existing qualified experiment environment')
    app_records = {}
    for name in sorted({row['case']['application'] for row in rows}):
        spec = read(HERE / 'applications.json')[name]
        info = inspect(name)
        if info['HostConfig']['CpusetMems'] != '0' or info['HostConfig']['Memory'] != 16 * 1024**3 or info['HostConfig']['CpuQuota'] != 0:
            blockers.append('Unexpected NUMA/memory/quota: ' + name)
        if Application(spec, '').pids():
            blockers.append('LC already active: ' + name)
        if name == 'specjbb':
            executable = spec['root'] + '/build/dist/jbb.jar'
        else:
            executable = spec['root'] + ('/bin/' if name == 'moses' else '/') + spec['executable']
        hashes = command(['docker', 'exec', name, 'sha256sum', executable])
        app_records[name] = {'image': info['Image'], 'primary_executable': hashes.strip()}
        for path in ['RPS_NOW', 'latency_of_last_second.txt']:
            command(['docker', 'exec', name, 'test', '-f', spec['root'] + '/' + path])
    if any(row['case']['BE'] for row in rows):
        assert command(['docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE]).strip() == IMAGE
        asset_identity = HERE / 'assets/identity.json'
        if not asset_identity.exists():
            blockers.append('Native assets/wrapper not prepared: run prepare-assets explicitly')
        else:
            for name, digest in read(asset_identity).items():
                if sha(HERE / 'assets' / name) != digest:
                    blockers.append('Prepared native asset changed: ' + name)
            for name, (_, _, digest) in ASSETS.items():
                if not (HERE / 'assets' / name).is_file() or sha(HERE / 'assets' / name) != digest:
                    blockers.append('Prepared native input/binary missing or changed: ' + name)
    return {'passed': not blockers, 'blockers': blockers, 'application_assets': app_records,
            'native_assets': read(HERE / 'assets/identity.json') if (HERE / 'assets/identity.json').exists() else None,
            'python': sys.executable, 'numpy_version': numpy_version, 'hardware_changed': False}


def input_fingerprint(item):
    import hashlib
    c = item['case']
    payload = {'application': item['application'], 'tau': item['tau0'],
               'case': {k: v for k, v in c.items() if k not in ('id', 'seed', 'ordinal', 'planned')}}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def technical_subset(rows):
    seen, answer = set(), []
    for row in rows:
        c = row['case']
        key = (c['stage'], c['application'], c['variant'], c['BE'])
        if key in seen:
            continue
        seen.add(key)
        item = copy.deepcopy(row)
        item['case'].update(seed=7151, id='technical_' + c['id'].rsplit('_s', 1)[0] + '_s7151')
        answer.append(item)
    for n, item in enumerate(answer):
        item['case'].update(ordinal=n + 1, planned=len(answer))
    return answer


def worker(input_file, out):
    import signal
    def stop(signum, frame):
        raise KeyboardInterrupt('Owned worker cancellation requested')
    signal.signal(signal.SIGTERM, stop)
    from engine import run_case
    item = read(input_file)
    result = run_case(out, item['case'], item['application'], item['tau0'], source_identity())
    if result['status'] != 'passed':
        return 1
    from audit import audit_case
    audit_case(out)
    return 0


def execute(rows, out, phase, qualification=None):
    import fcntl
    if out.exists():
        raise FileExistsError('Output directory already exists; never overwrite or silently retry')
    if any(row['input_blockers'] for row in rows):
        raise ValueError('Unresolved inputs: ' + str(sorted({e for row in rows for e in row['input_blockers']})))
    identity = source_identity()
    if phase == 'evaluation':
        q = read(qualification) if qualification else {}
        if not q.get('passed') or q.get('source_identity') != identity:
            raise ValueError('Evaluation requires matching successful technical qualification')
        needed = {(r['case']['stage'], r['case']['application'], r['case']['variant'], r['case']['BE']) for r in rows}
        assert needed <= {tuple(x) for x in q['qualified_components']}, 'Technical component coverage incomplete'
        assert {input_fingerprint(r) for r in rows} <= set(q['input_fingerprints']), 'Technical inputs/calibration changed'
    out.mkdir(parents=True)
    save(out / 'resolved_plan.json', {'rows': rows, 'phase': phase, 'source_identity': identity})
    lock_path = Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock')
    finished = []
    with lock_path.open('a+') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        idle()
        preflight = readonly_preflight(rows)
        save(out / 'preflight.json', preflight)
        if not preflight['passed']:
            raise RuntimeError('Preflight blockers retained: ' + str(preflight['blockers']))
        if phase == 'evaluation':
            assert all(q['preflight_assets'].get(app) == assets for app, assets in preflight['application_assets'].items()), 'LC executable/image identity changed'
            assert q['native_assets'] == preflight['native_assets'], 'Prepared BE assets/wrapper changed'
        pmu = Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms')
        original = pmu.read_text().strip()
        save(out / 'pmu_original.json', {'value': original})
        failure = None
        process = None
        try:
            subprocess.run(['sudo', '-n', 'tee', str(pmu)], input='1\n', text=True, capture_output=True, check=True)
            assert pmu.read_text().strip() == '1'
            for item in rows:
                c = item['case']
                input_file = out / (c['id'] + '.input.json')
                save(input_file, item)
                # Each case has an isolated worker, so RSS/CPU do not carry over from a prior case.
                log = out / (c['id'] + '.worker.log')
                with log.open('w') as stream:
                    process = subprocess.Popen([sys.executable, str(HERE / 'run.py'), 'worker', '--input', str(input_file),
                                                '--out', str(out / c['id'])], stdout=stream, stderr=subprocess.STDOUT)
                    # The worker's bounded loop owns cleanup. Do not externally kill
                    # it before it has restored hardware and captured evidence.
                    while process.poll() is None:
                        save(out / 'batch_status.json', {'active': c['id'], 'pid': process.pid, 'completed': len(finished), 'planned': len(rows)})
                        time.sleep(2)
                    if process.returncode != 0:
                        raise RuntimeError('Worker/audit failed; no retry: ' + c['id'])
                finished.append(c['id'])
                save(out / 'completed.json', finished)
        except BaseException as exc:
            failure = repr(exc)
            if process is not None and process.poll() is None:
                import signal
                process.send_signal(signal.SIGINT)
                # Keep the exclusive lease and PMU setting until owned cleanup is complete.
                while process.poll() is None:
                    time.sleep(.2)
            raise
        finally:
            subprocess.run(['sudo', '-n', 'tee', str(pmu)], input=original + '\n', text=True, capture_output=True, check=True)
            restored = pmu.read_text().strip() == original
            save(out / 'exit.json', {'complete': len(finished) == len(rows) and failure is None,
                'completed': len(finished), 'planned': len(rows), 'failure': failure, 'pmu_restored': restored})
            assert restored
    if phase == 'technical':
        components = sorted({(r['case']['stage'], r['case']['application'], r['case']['variant'], r['case']['BE'] or '') for r in rows})
        dynamic_needed = {r['case']['application'] for r in rows if r['case']['stage'] == 'E' and r['case']['variant'] == 'joint'}
        dynamic_covered = set()
        for item in rows:
            c = item['case']
            if c['stage'] != 'E' or c['variant'] != 'joint':
                continue
            folder = out / c['id']
            epochs = read(folder / 'policy_parameters.json')['active_iie']['epochs']
            if read(folder / 'RF_results.json') and any(len(epoch['fit']) == 10 for epoch in epochs):
                dynamic_covered.add(c['application'])
        blockers = ['Real RF/action/ten-half-second-sample coverage missing for ' + app for app in sorted(dynamic_needed - dynamic_covered)]
        save(out / 'technical_qualification.json', {'passed': not blockers, 'source_identity': identity,
            'qualified_components': [[s, a, v, b or None] for s, a, v, b in components],
            'input_fingerprints': sorted({input_fingerprint(r) for r in rows}),
            'preflight_assets': preflight['application_assets'], 'native_assets': preflight['native_assets'],
            'coverage_blockers': blockers, 'dynamic_covered_apps': sorted(dynamic_covered), 'runs': finished})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'preflight', 'prepare-assets', 'run', 'worker'])
    parser.add_argument('--stages', nargs='+', default=['B', 'C', 'E', 'F'])
    parser.add_argument('--apps', nargs='+')
    parser.add_argument('--registry', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--phase', choices=['technical', 'evaluation'], default='technical')
    parser.add_argument('--qualification', type=Path)
    parser.add_argument('--input', type=Path)
    parser.add_argument('--case-ids', nargs='+', help='Explicit selected original case IDs; no implicit retry/resume')
    parser.add_argument('--resolved-input', type=Path, help='Explicit preparation matrix, e.g. Login selection collector plan')
    args = parser.parse_args()
    verify_vendor()
    if args.action == 'prepare-assets':
        from backend import prepare_assets
        prepare_assets()
        return
    if args.action == 'worker':
        raise SystemExit(worker(args.input.resolve(), args.out.resolve()))
    rows = read(args.resolved_input)['rows'] if args.resolved_input else plan(args.stages, args.apps, read(args.registry) if args.registry else {})
    if args.case_ids:
        selected = set(args.case_ids)
        known = {row['case']['id'] for row in rows}
        if not selected <= known:
            parser.error('Unknown selected case IDs: ' + str(selected - known))
        rows = [row for row in rows if row['case']['id'] in selected]
        for n, row in enumerate(rows):
            row['case'].update(ordinal=n + 1, planned=len(rows))
    if args.action == 'plan':
        result = {'rows': rows, 'runs': len(rows), 'input_blockers': sorted({e for r in rows for e in r['input_blockers']}), 'hardware_started': False}
        if args.out:
            save(args.out, result)
        print(json.dumps({k: v for k, v in result.items() if k != 'rows'}))
    elif args.action == 'preflight':
        result = readonly_preflight(rows)
        if args.out:
            save(args.out, result)
        print(json.dumps(result))
    else:
        execute(technical_subset(rows) if args.phase == 'technical' else rows, args.out.resolve(), args.phase, args.qualification)


if __name__ == '__main__':
    main()
