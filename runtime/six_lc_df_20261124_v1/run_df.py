"""Run authorized F27 + D36 after Login300 and per-condition technical gates."""
import argparse
import copy
import csv
import json
import os
import select
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

APPS = ('masstree', 'specjbb', 'login')
F_SEEDS = (6601, 6603, 6605)


def f_rows(applications, make):
    rows = []
    for app in APPS:
        spec = applications[app]
        assert spec['initial_tau'] is not None and spec['system_low_qps'] is not None
        for index, seed in enumerate(F_SEEDS):
            modes = ['off', 'EIE+A+RF', 'full']
            modes = modes[index:] + modes[:index]
            for mode in modes:
                case = make('F', app, seed, mode, [[0, spec['system_low_qps']]], 120)
                case.update(experiment_identity='six_LC_DF_additional_three_v1_20261124',
                    calibration_reference_QPS=spec['system_low_qps'])
                rows.append({'case': case, 'application': copy.deepcopy(spec),
                    'tau0': spec['initial_tau'], 'input_blockers': []})
    for n, row in enumerate(rows): row['case'].update(ordinal=n + 1, planned=len(rows))
    return rows


def wait_for_preparation(root, pid, read, status):
    qualification = root / 'qualification.json'
    if qualification.exists():
        assert read(qualification)['passed']; return read(qualification)
    state = read(root / 'status.json')
    if state['state'] == 'needs_attention': raise RuntimeError('Login preparation failed: ' + str(state.get('failure')))
    # Some qualified Conda builds omit os.pidfd_open although the system Python has it.
    # Both paths wait for this exact prep process; neither launches model checks per minute.
    status('waiting_for_Login300_preparation', prep_pid=pid, preparation=str(root))
    opener = getattr(os, 'pidfd_open', None)
    fd = None
    if opener is not None:
        try: fd = opener(pid)
        except OSError: pass
    if fd is not None:
        try:
            poller = select.poll(); poller.register(fd, select.POLLIN)
            poller.poll(1800 * 1000)
        finally: os.close(fd)
    else:
        waiter = subprocess.Popen(['tail', '--pid=' + str(pid), '--sleep-interval=2', '-f', '/dev/null'],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            if waiter.wait(timeout=1800): raise RuntimeError('Preparation process-exit waiter failed')
        finally:
            if waiter.poll() is None:
                waiter.terminate(); waiter.wait(timeout=10)
    if not qualification.exists() or not read(qualification).get('passed'):
        raise RuntimeError('Login preparation did not publish a passing qualification; no F/D started')
    return read(qualification)


def save_F_statistics(root, folders, results, read, save):
    costs = []
    for folder, row in zip(folders, results):
        summary = read(folder / 'summary.json')
        duration = summary['LC_exit_seconds'] - summary['ROI_seconds']
        costs.append({**row, 'duration_seconds': duration,
            'runner_CPU_percent_one_core': 100 * row['runner_and_children_CPU_seconds'] / duration,
            'runner_RSS_MiB': row['runner_peak_RSS_bytes'] / 2**20,
            'algorithm_CPU_percent_one_core': 100 * row['algorithm_CPU_seconds'] / duration})
    by_cell = {(r['application'], r['variant'], r['seed']): r for r in costs}
    pairs = []
    for row in costs:
        if row['variant'] == 'off': continue
        base = by_cell[(row['application'], 'off', row['seed'])]
        pairs.append({'application': row['application'], 'variant': row['variant'], 'seed': row['seed'],
            'P99_change_pct': 100 * (row['P99_ms'] / base['P99_ms'] - 1),
            'extra_runner_CPU_pct_one_core': row['runner_CPU_percent_one_core'] - base['runner_CPU_percent_one_core'],
            'extra_RSS_MiB': row['runner_RSS_MiB'] - base['runner_RSS_MiB'], 'RF_calls': row['RF_calls'],
            'algorithm_CPU_pct_one_core': row['algorithm_CPU_percent_one_core']})
    groups = []
    for app in APPS:
        for variant in ('EIE+A+RF', 'full'):
            selected = [p for p in pairs if p['application'] == app and p['variant'] == variant]
            assert len(selected) == 3
            groups.append({'application': app, 'variant': variant, 'pairs': len(selected),
                **{'median_' + k: median(p[k] for p in selected) for k in
                   ('P99_change_pct', 'extra_runner_CPU_pct_one_core', 'extra_RSS_MiB', 'algorithm_CPU_pct_one_core')},
                'RF_calls_total': sum(p['RF_calls'] for p in selected)})
    for name, data in [('overhead_paired.csv', pairs), ('overhead_summary.csv', groups)]:
        with (root / name).open('w', newline='', encoding='utf-8-sig') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(data[0])); writer.writeheader(); writer.writerows(data)
    save(root / 'F_costs.json', {'runs': costs, 'same_seed_pairs': pairs, 'groups': groups,
        'CPU_scope': 'Whole-case runner and reaped CLI/perf children normalized by measured LC wall seconds; paired off difference',
        'memory_scope': 'Independent worker peak RSS; MiB differences',
        'dynamic_learning_cost_included': False, 'RF_calls_are_natural': True})


def RF_microbenchmark(source, droot, out, read, save, sha):
    """Single-input deployed inference on held-out real inputs, with no LC running."""
    import fcntl
    import platform
    import numpy as np
    from rf_inference import FrozenRF
    from run import idle
    with Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB); idle()
        mapping = read(droot / 'completed_cases.json'); result = {}
        for app in APPS:
            datasets = [droot / relative / 'D_result.json' for relative in mapping.values()
                        if read(droot / relative / 'case.json')['application'] == app]
            samples = [sample for path in datasets for sample in read(path)['samples']]
            assert len(samples) == 360
            before = time.perf_counter_ns()
            forest = FrozenRF(source / 'models' / app / 'rf_arrays.npz')
            load_ms = (time.perf_counter_ns() - before) / 1e6
            for sample in samples[:32]: forest.infer([sample['input']])
            order = np.random.default_rng(7411).permutation(len(samples))
            wall, cpu = [], []
            for repeat in range(3):
                for index in order:
                    sample = samples[int(index)]; vector = [sample['input']]
                    t0, c0 = time.perf_counter_ns(), time.process_time_ns()
                    prediction, probabilities, _ = forest.infer(vector)
                    cpu.append((time.process_time_ns() - c0) / 1e6)
                    wall.append((time.perf_counter_ns() - t0) / 1e6)
                    assert int(prediction[0]) == sample['prediction']
                    assert np.allclose(probabilities[0], sample['probabilities'], atol=1e-12, rtol=1e-12)
            result[app] = {'distinct_physical_inputs': len(samples), 'repeats': 3, 'timed_calls': len(wall),
                'warmup_calls': 32, 'model_load_wall_ms': load_ms,
                'wall_median_ms': float(np.median(wall)), 'wall_P95_ms': float(np.quantile(wall, .95)),
                'CPU_median_ms': float(np.median(cpu)), 'CPU_P95_ms': float(np.quantile(cpu, .95)),
                'input_sources': [{'path': str(p), 'sha256': sha(p)} for p in datasets]}
        save(out, {'applications': result, 'python': sys.version, 'numpy': np.__version__,
            'platform': platform.platform(), 'CPU_affinity': sorted(os.sched_getaffinity(0)),
            'scope': 'Server idle; single-input deployed FrozenRF inference only, separate from online LC overhead',
            'timer': 'perf_counter_ns / process_time_ns; no subtraction of timer overhead'})


def run(source, root, preparation, prep_pid):
    sys.path.insert(0, str(source))
    from common import read, save, sha, verify_vendor
    from run import source_identity
    from design import make
    from supervise import supervise, wait_for_runner
    root.mkdir(parents=True, exist_ok=False)
    completed = []; frozen = None
    def state(phase, status='running', **extra):
        save(root / 'status.json', {'phase': phase, 'state': status, 'completed_stages': completed,
            'inspection_seconds': 3600, 'planned_formal': {'F': 27, 'D': 36},
            'observed_utc': datetime.now(timezone.utc).isoformat(), **extra})

    def command(label, args):
        assert source_identity() == frozen, 'Frozen execution input/source changed'
        state(label, log=str(root / (label + '.log')))
        with (root / (label + '.log')).open('w') as log:
            child = subprocess.Popen([sys.executable, *map(str, args)], cwd=source, stdout=log, stderr=subprocess.STDOUT)
            try:
                code = wait_for_runner(child, lambda: state(label, pid=child.pid), 3600)
            except BaseException:
                if child.poll() is None:
                    import signal
                    child.send_signal(signal.SIGINT); child.wait()
                raise
        assert source_identity() == frozen
        if code: raise RuntimeError(label + ' failed; retained logs and attempts')
        completed.append(label)

    try:
        ready = wait_for_preparation(preparation, prep_pid, read, state)
        verify_vendor(); frozen = source_identity()
        assert ready['source_identity'] == frozen
        apps = read(source / 'applications.json')
        save(root / 'authorization.json', {'scope': 'New F27+D36 for Masstree, Specjbb, Login; old three preserved',
            'user_start_authorized': True, 'Login_preparation': str(preparation),
            'Login_qualification_sha256': sha(preparation / 'qualification.json'), 'source_identity': frozen,
            'inspection_seconds': 3600, 'technical_gates': True,
            'quality_or_wrong_predictions_do_not_trigger_retries': True})
        rows = f_rows(apps, make); matrix = root / 'F27_input.json'; save(matrix, {'rows': rows})
        technical = root / 'F_technical'
        command('F_technical9', [source / 'run.py', 'run', '--resolved-input', matrix, '--phase', 'technical', '--out', technical])
        q = technical / 'technical_qualification.json'; assert read(q)['passed']
        watch = root / 'F_formal_watch'; state('F_formal27', watch_status=str(watch / 'watch_status.json'))
        if supervise(rows, watch, q, max_retries=2, poll_seconds=3600):
            raise RuntimeError('F formal needs attention; successes retained')
        folders = [watch / p for p in read(watch / 'completed_cases.json').values()]
        assert len(folders) == 27
        completed.append('F_formal27')
        # Independently check every real inference against the original serialized sklearn forest.
        import joblib
        import numpy as np
        originals = {a: joblib.load(source / 'models' / a / 'RF_candidate.joblib') for a in APPS}
        rf_count = 0
        for f in folders:
            app = read(f / 'case.json')['application']; model = originals[app]
            for item in read(f / 'RF_results.json'):
                x = np.asarray([item['input_vector']]); pred = model.predict(x)
                assert int(pred[0]) == item['prediction']
                assert np.allclose(model.predict_proba(x)[0], item['probabilities'], rtol=1e-12, atol=1e-12)
                rf_count += 1
        save(root / 'F_original_RF_verification.json', {'passed': True, 'actual_RF_calls': rf_count,
            'no_forced_inference': True, 'runs': len(folders)})
        from analyze import one, summarize
        results = [one(f) for f in folders]
        save(root / 'F_results.json', summarize(results))
        save_F_statistics(root, folders, results, read, save)
        # D owns a separate isolated child per run, pressure witnesses and original-model scoring.
        from d_recognition import make_rows
        module = Path(__file__).with_name('d_recognition.py')
        assert module.exists(), 'D code must have been reviewed and deployed before dispatch'
        d_sha = sha(module)
        metadata = {a: read(source / 'models' / a / 'model_identity.json') for a in APPS}
        drows = make_rows(apps, metadata); assert len(drows) == 36
        dmatrix = root / 'D36_input.json'; save(dmatrix, {'rows': drows})
        dtechnical = root / 'D_technical'
        command('D_technical12', [module, '--source', source, '--input', dmatrix, '--out', dtechnical, '--phase', 'technical'])
        assert sha(module) == d_sha
        dq = dtechnical / 'technical_qualification.json'; assert read(dq)['passed']
        command('D_formal36', [module, '--source', source, '--input', dmatrix,
            '--out', root / 'D_formal', '--phase', 'evaluation', '--qualification', dq])
        assert sha(module) == d_sha
        state('RF_inference_microbenchmark')
        RF_microbenchmark(source, root / 'D_formal', root / 'RF_inference_microbenchmark.json', read, save, sha)
        completed.append('RF_inference_microbenchmark')
        save(root / 'completion.json', {'passed': True, 'F_formal': 27, 'D_formal': 36,
            'old_three_LC_results_preserved': True, 'source_identity': frozen,
            'D_implementation_sha256': d_sha, 'formal_total': 63, 'technical_separate': True})
        state('DF63_complete', 'complete', new_formal_successes=63)
        return 0
    except BaseException as exc:
        previous = read(root / 'status.json')['phase'] if (root / 'status.json').exists() else 'startup'
        state(previous, 'needs_attention', failure=repr(exc), traceback=traceback.format_exc())
        print(traceback.format_exc(), flush=True); return 2


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True); p.add_argument('--out', type=Path, required=True)
    p.add_argument('--preparation', type=Path, required=True); p.add_argument('--prep-pid', type=int, required=True)
    a = p.parse_args(); raise SystemExit(run(a.source.resolve(), a.out.resolve(), a.preparation.resolve(), a.prep_pid))
