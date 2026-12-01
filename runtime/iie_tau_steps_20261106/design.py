"""Portable design. Imports and --describe never contact the experiment host."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORE = ROOT/'core_control_20261103'
LOAD = ROOT/'load_only_20261104'
PRIOR = ROOT/'iie_policy_20261104_v2'
SOURCES = ['protocol.json', 'design.py', 'support.py', 'tau_policy.py', 'case_engine.py',
           'engine_origin.json', 'run_batch.py', 'audit_batch.py', 'verify_ready.py',
           'analyze_tau.py', 'check_tau.py', 'run_all.sh', 'status.sh']
PRIOR_SOURCES = ['protocol.json', 'design.py', 'step_controller.py', 'case_engine.py', 'engine_origin.json',
                 'support.py', 'run_batch.py', 'audit_batch.py', 'analyze_batch.py', 'verify_ready.py',
                 'check_offline.py', 'run_resource.sh', 'run_policy.sh', 'atomic_io.py', 'input_driver.py', 'clock_guard.py']


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def spec():
    return read(HERE/'protocol.json')


def parameters(case=None):
    p, s = read(CORE/'protocol.json'), spec()
    p.update({k: s[k] for k in ['version', 'role', 'scope']})
    p.update(initial_cores=3, initial_ways=8, max_cores=6, max_ways=8, iie_cpu_step=1)
    p['closedloop_spec'] = s
    p['qps_switch_seconds'], p['evaluation_high_seconds'] = s['switch_seconds'], s['high_seconds']
    p['evaluation_seeds'] = s['evaluation_seeds']
    p.pop('evaluation_high_qps', None)
    p['metric_rule'] = 'Original signed10PC IIE relative to initial mu0 for all4strategies;no baseline rebuilding.'
    p['action_rule'] = s['rules']
    p['calibration_rule'] = 'Reuse independent3core tau0 and its full provenance;S2 postaction Q95 is an online boundary,not independently certified safe tau.'
    p['evaluation_rule'] = s['order']
    if case is not None:
        p['iie_cpu_step'] = None if case['strategy'] == 'S4' else 1
    return p


def cases(phase):
    s, rows = spec(), []
    if phase not in ['preflight', 'evaluation']:
        raise ValueError('Unknown phase')
    seeds = s['preflight_seeds'] if phase == 'preflight' else s['evaluation_seeds']
    high = s['preflight_high_seconds'] if phase == 'preflight' else s['high_seconds']
    for i, seed in enumerate(seeds):
        levels = s['high_qps_levels'][::(-1 if i % 2 else 1)]
        for qps in levels:
            offset = (i+2*s['high_qps_levels'].index(qps)) % 4
            modes = s['strategies'][offset:]+s['strategies'][:offset]
            for strategy in modes:
                rows.append({'id': f'{phase}_{strategy}_q{qps}_s{seed}', 'strategy': strategy,
                             'mode': 'I', 'observer': False, 'with_be': False, 'high_qps': qps,
                             'seed': seed, 'initial_cores': 3, 'cpu_step': None if strategy == 'S4' else 1,
                             'switch_seconds': s['switch_seconds'], 'high_seconds': high})
    validate_cases(rows, phase)
    return rows


def validate_cases(rows, phase):
    s = spec()
    if phase not in ['preflight', 'evaluation']:
        raise ValueError('Unknown phase')
    seeds = s['preflight_seeds'] if phase == 'preflight' else s['evaluation_seeds']
    if set(s['preflight_seeds']) & set(s['evaluation_seeds']) or min(seeds) < 1300:
        raise ValueError('Separate fresh check/evaluation seeds required')
    expected = {(q, seed, st) for q in s['high_qps_levels'] for seed in seeds for st in s['strategies']}
    keys = [(c['high_qps'], c['seed'], c['strategy']) for c in rows]
    if len(keys) != len(expected) or set(keys) != expected or len({c['id'] for c in rows}) != len(rows):
        raise ValueError('Incomplete/duplicate independent physical matrix')
    high = s['preflight_high_seconds'] if phase == 'preflight' else s['high_seconds']
    for c in rows:
        if (c['mode'] != 'I' or c['observer'] or c['with_be'] or c['initial_cores'] != 3
                or c['cpu_step'] != (None if c['strategy'] == 'S4' else 1) or c['switch_seconds'] != 60 or c['high_seconds'] != high):
            raise ValueError('Unexpected input/resources/actions')


def allocation(r):
    cursor, cores, total = r['roi_seconds'], 3, 0.
    for a in r['actions']:
        if not cursor <= a['verified_seconds'] <= r['LC_exit_seconds']:
            raise ValueError('Action outside ordered ROI')
        total += cores*(a['verified_seconds']-cursor)
        cursor, cores = a['verified_seconds'], a['to_cores']
    return total+cores*(r['LC_exit_seconds']-cursor)
