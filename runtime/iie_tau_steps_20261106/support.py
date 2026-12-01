"""Linux dependencies; preserve frozen acquisition/calibration identities."""
import sys
from design import HERE, ROOT, CORE, LOAD, PRIOR, SOURCES, PRIOR_SOURCES, read, save, sha, spec, parameters

sys.path.insert(0, str(LOAD))
import experiment as load
core = load.core
from common import PREP, OLD, MODEL, RF_FEATURES, IMAGE, command, inspect, load_base, asset_check, Signals
sys.path.insert(0, str(PRIOR))
sys.path.insert(0, str(HERE))


def inherited():
    recorded = read(PRIOR/'readiness.json')['source_identities']
    if set(recorded['new_sources']) != set(PRIOR_SOURCES):
        raise RuntimeError('Unexpected inherited source contract')
    current = {'new_sources': {n: sha(PRIOR/n) for n in PRIOR_SOURCES},
               'shared': load.identities(), 'original_engine': sha(CORE/'run_cases.py')}
    if current != recorded:
        raise RuntimeError('Previously qualified source identities changed')
    return current


def identities():
    return {'new_sources': {n: sha(HERE/n) for n in SOURCES},
            'inherited': inherited(), 'prior_qualification_sha256': sha(PRIOR/'readiness.json')}


def calibration():
    result = load.calibration()
    if result['tau'] != 1.2752883031965818 or result['highest_profiled_safe_qps'] != 1200:
        raise RuntimeError('Original independent tau changed; do not refit on this experiment')
    from clock_guard import inspect_latencies
    import numpy as np
    for record in read(result['path'])['calibration_runs']:
        d = __import__('pathlib').Path(record['summary_path']).parent
        r = read(d/'summary.json')
        raw = np.fromfile(d/'captured/lats.bin', dtype=np.uint64).reshape(-1, 3)
        if not inspect_latencies(raw, r['LC_exit_seconds'], read(d/'reports.json'))['passed']:
            raise RuntimeError('Original calibration clock integrity failed')
    return result


def prerequisite():
    result = {}
    for key, phase, expected in [
        ('prior_resource', 'resource', {(q, n, seed) for q in [1800, 3000] for n in [3, 4, 5] for seed in [901, 902]}),
        ('prior_policy', 'policy', {(q, n, seed) for q in [1800, 3000] for n in [1, 2] for seed in [921, 922, 923]})]:
        root = ROOT/spec()[key]
        p, b, a = read(root/'protocol.json'), read(root/'batch_summary.json'), read(root/'read_only_audit.json')
        actual = {(c['high_qps'], c['initial_cores'] if phase == 'resource' else c['cpu_step'], c['seed']) for c in p['cases']}
        if (p['phase'] != phase or actual != expected or len(p['cases']) != 12
                or not b['all_passed'] or b['completed'] != 12 or not a['passed']
                or read(root/'manifest.json')['development_sources'] != inherited()):
            raise RuntimeError('Prior completed development batch changed or failed')
        summaries = {}
        for c in p['cases']:
            path = root/c['id']/'summary.json'
            r = read(path)
            if r['status'] != 'passed' or not all(r['checks'].values()):
                raise RuntimeError('Prior case technical audit failed')
            summaries[c['id']] = sha(path)
        result[key] = {'path': str(root), 'batch_sha256': sha(root/'batch_summary.json'),
                       'audit_sha256': sha(root/'read_only_audit.json'), 'summary_sha256': summaries}
    previous = ROOT/spec()['previous_closedloop']
    p, b, a = read(previous/'protocol.json'), read(previous/'batch_summary.json'), read(previous/'read_only_audit.json')
    expected = {(q, s, st) for q in [1800, 3000] for s in [1201, 1202, 1203] for st in ['S0', 'S1', 'S2']}
    actual = {(c['high_qps'], c['seed'], c['strategy']) for c in p['cases']}
    frozen = read(previous/'manifest.json')['closedloop_sources']
    old_code = ROOT/'iie_closedloop_20261106'
    if (actual != expected or len(p['cases']) != 18 or not b['all_passed'] or b['completed'] != 18
            or not a['passed'] or a['totals']['requests'] != 4536001
            or any(sha(old_code/n) != h for n, h in frozen['new_sources'].items())
            or read(previous/'manifest.json')['qualification']['qualification_sha256'] != sha(old_code/'readiness.json')):
        raise RuntimeError('Completed18trial source/data qualification changed')
    result['previous_closedloop'] = {'path': str(previous), 'protocol_sha256': sha(previous/'protocol.json'),
        'batch_sha256': sha(previous/'batch_summary.json'), 'audit_sha256': sha(previous/'read_only_audit.json'),
        'summary_sha256': {c['id']: sha(previous/c['id']/'summary.json') for c in p['cases']},
        'old_source_sha256': frozen['new_sources']}
    return result


state = load.state
require_idle = load.require_idle
protocol = parameters
