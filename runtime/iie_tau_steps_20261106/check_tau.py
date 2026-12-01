"""Synthetic controls and independent replay only;no benchmark/hardware access."""
import ast
import copy
import importlib.util
import json
import sys
import types
from unittest.mock import patch
import numpy as np
from design import HERE, CORE, SOURCES, cases, parameters, read, sha, validate_cases
from tau_policy import ActivePolicy, quantile, resource_step
from audit_batch import replay_policy, formula_audit, equal


def rejects(fn):
    try:
        fn()
    except (ValueError, RuntimeError, AssertionError):
        return
    raise AssertionError('Invalid condition accepted')


def fixture(strategy, changes=((50, 3.),), until=210, invalid=(), missing=(), tau0=1.2752883031965818):
    p = parameters(); p['eie_features'], p['iie_features'] = ['a'], ['a', 'b']
    info = importlib.util.spec_from_file_location('_tau_frozen_signals', CORE.parent/'core_abci_20261103/mechanisms.py')
    module = importlib.util.module_from_spec(info); info.loader.exec_module(module)
    signal = module.Signals(p['eie_features'], p['iie_features'])
    control = ActivePolicy(strategy, p['iie_features'], tau0)
    frames, actions, cores = [], [], 3
    for i in range(until):
        if i in missing:
            continue
        ratio = 1.
        for when, value in changes:
            if i >= when:
                ratio = value
        rates = {'a': 100.*ratio, 'b': 200.*ratio}
        obs = signal.update(None if i in invalid else rates)
        state = control.observe(len(frames), float(i), float(i+1), i+1.05,
                                None if i in invalid else rates, obs, signal.baseline, cores)
        f = {'stream_frame_id': len(frames), 'begin_seconds': float(i), 'end_seconds': float(i+1),
             'observed_seconds': i+1.05, 'interval_seconds': 1., 'kind': 'main', 'eligible_roi': True,
             'full_interval': True, 'suppress_detector': False, 'valid': i not in invalid,
             'rates': rates, 'signals': obs, 'policy': state}
        frames.append(f)
        if state['ticket'] is not None:
            ticket = state['ticket']; f['ticket'] = ticket
            action = {**ticket, 'verified': True, 'start_seconds': i+1.1, 'verified_seconds': i+1.2}
            control.intervene(action); actions.append(action); cores = action['to_cores']
    snapshot, count = replay_policy(frames, actions, p, tau0, strategy)
    assert equal(snapshot, control.snapshot()) and count == len(frames)
    base, n = formula_audit(frames, p)
    assert equal(base, signal.baseline) and n > 0
    return control, frames, actions, p


def check():
    checks = []
    for path in HERE.glob('*.py'):
        ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
    assert all((HERE/n).is_file() for n in SOURCES)
    origin = read(HERE/'engine_origin.json')
    assert sha(CORE.parent/origin['source']) == origin['source_sha256']
    for phase, count, budget in [('preflight', 8, 2016000), ('evaluation', 24, 6048000)]:
        rows = cases(phase)
        assert len(rows) == count and sum(600*r['switch_seconds']+r['high_qps']*r['high_seconds'] for r in rows) == budget
        for key, val in [('with_be', True), ('observer', True), ('initial_cores', 4), ('strategy', 'S1')]:
            bad = copy.deepcopy(rows); bad[0][key] = val
            rejects(lambda: validate_cases(bad, phase))
        rejects(lambda: validate_cases(rows[:-1]+[rows[0]], phase))
        assert all(parameters(c)['iie_cpu_step'] == (None if c['strategy'] == 'S4' else 1) for c in rows)
    positions = {s: [] for s in ['S0', 'S2', 'S3', 'S4']}
    for q in [1800, 3000]:
        blocks = [[c['strategy'] for c in cases('evaluation') if c['seed'] == seed and c['high_qps'] == q]
                  for seed in [1301, 1302, 1303]]
        assert all(len({b.index(st) for b in blocks}) == 3 for st in positions)
        for block in blocks:
            for st in positions:
                positions[st].append(block.index(st))
    assert all(max(v.count(i) for i in range(4))-min(v.count(i) for i in range(4)) <= 1 for v in positions.values())
    checks.append('24physical cases and8separate checks;fresh seeds;budgets;near-balanced positions;forbidden factors')
    fixtures = {s: fixture(s) for s in ['S0', 'S2', 'S3', 'S4']}
    assert len(fixtures['S0'][2]) == 3 and len(fixtures['S2'][2]) == 1
    assert len(fixtures['S3'][2]) == 3 and len(fixtures['S4'][2]) == 1
    assert fixtures['S4'][2][0]['to_cores'] == 5
    for st, (m, fs, actions, p) in fixtures.items():
        assert m.base == m.base0 == {'a': 100., 'b': 200.}
        assert all(equal(f['policy']['value'], f['signals']['iie']) for f in fs if f['policy']['ready'])
        assert all(not f['policy']['ready'] and not f['policy']['alarm'] for f in fs if f['policy']['fit_member'])
        assert all(a['to_cores'] <= 6 and a['to_cores'] > a['from_cores'] for a in actions)
    checks.append('all4retainmu0;S0/S2+1;S3repeated actions;S4ratio step;no fitting-frame validation')
    s2, s3 = fixtures['S2'][0], fixtures['S3'][0]
    assert s2.epochs[0]['fit'] == s3.epochs[0]['fit']
    assert equal(s2.epochs[0]['candidate_tau'], s3.epochs[0]['candidate_tau'])
    assert equal(s2.epochs[0]['tau_after'], 2.)
    updates = s3.epochs[0]['tau_updates']
    assert equal(updates[0]['after'], .5*s3.tau0+.5*2.)
    assert len(updates) == 3 and all(equal(u['after'], .5*u['before']+.5*u['candidate']) for u in updates)
    for epoch in s3.epochs:
        assert all(u['candidate'] == epoch['candidate_tau'] for u in epoch['tau_updates'])
    fs = fixtures['S3'][1]; second = fixtures['S3'][2][1]
    trigger = fs[second['trigger_frame_id']]['policy']
    assert trigger['threshold'] == trigger['tau_after_observation'] == second['threshold']
    assert trigger['tau_update_kind'] is None
    checks.append('same20frames/Q95;beta0.5 causal publish;fixed candidate;no next-tau use or smoothing on action frame')
    broken, trace, acts, p = fixture('S3', invalid=(180,), missing=(181,))
    assert not any(u['frame_id'] == 180 for e in broken.epochs for u in e['tau_updates'])
    # Frame IDs after a missing sample differ from wall indices;the invalid wall180 was retained.
    invalid = next(f for f in trace if f['begin_seconds'] == 180.)
    assert invalid['policy']['tau_update_kind'] is None
    assert invalid['policy']['threshold'] == invalid['policy']['tau_after_observation']
    checks.append('invalid/missing observations break confirmation and do not advance smoothing')
    rising, trace, acts, p = fixture('S3', changes=((50, 3.), (180, 9.)), until=230)
    assert rising.epochs[-1]['candidate_tau'] == 2.
    assert any(f['policy']['value'] == 8. and f['policy']['candidate_tau'] == 2. for f in trace)
    checks.append('future IIEnoise/load never refits current fixed smoothing candidate')
    for r, step in [(1.01, 1), (1.49, 1), (1.5, 2), (2.49, 2), (2.5, 3), (2.8, 3), (4.7, 5)]:
        s = resource_step('S4', r, 1., 3)
        assert s['requested_cpu_step'] == step and s['iie_cpu_step'] == min(step, 3)
    s = resource_step('S4', 4.7, 1., 1)
    assert s['requested_cpu_step'] == 5 and s['iie_cpu_step'] == 1
    assert resource_step('S4', 1., 0., 3)['iie_cpu_step'] == 1
    assert resource_step('S4', 1., -.5, 3)['ratio_status'] == 'nonpositive_tau_plus1_fallback'
    s = resource_step('S4', 1e308, 1e-308, 3)
    assert s['ratio'] is None and s['iie_cpu_step'] == 3
    checks.append('user half-up not bankers rounding;no single-action cap;remaining-budget clamp;nonpositive/overflow handling')
    high, trace, acts, p = fixture('S4', changes=((50, 5.),))
    assert len(acts) == 1 and acts[0]['to_cores'] == 6 and acts[0]['requested_cpu_step'] == 3
    assert len(high.epochs[0]['fit']) == 20
    checks.append('S4actual3to6 and fitting at cap;raw initialbaseline unchanged')
    for ratio, target in [(0.5, -.5), (1., 0.)]:
        m, _, _, _ = fixture('S2', changes=((50, 3.), (54, ratio)))
        assert equal(m.tau, target)
    late, trace, acts, p = fixture('S3', until=68)
    assert 0 < len(late.epochs[0]['fit']) < 20 and late.epochs[0]['candidate_tau'] is None
    assert not trace[-1]['policy']['ready']
    checks.append('negative/zero estimates retained;unfinished fitting unknown')
    for size in [2, 20, 71]:
        values = np.random.default_rng(42).normal(size=size).tolist()
        assert equal(quantile(values), float(np.quantile(values, .95)))
    for st in ['S2', 'S3', 'S4']:
        m, trace, acts, p = fixtures[st]
        bad = copy.deepcopy(trace)
        next(f for f in bad if f['policy']['tau_update_kind'])['policy']['tau_after_observation'] += .2
        rejects(lambda: replay_policy(bad, acts, p, m.tau0, st))
        bad_actions = copy.deepcopy(acts); bad_actions[0]['to_cores'] -= 1
        rejects(lambda: replay_policy(trace, bad_actions, p, m.tau0, st))
    checks.append('independent NumPy audit rejects tampered tau publications and CPU actions')
    tree = ast.parse((HERE/'tau_policy.py').read_text(encoding='utf-8'))
    assert [n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)] == ['copy', 'math']
    assert {'qps', 'p99', 'latency', 'reports'}.isdisjoint({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)})
    fake_support = types.ModuleType('support')
    for name in ['HERE', 'ROOT', 'PREP', 'OLD', 'MODEL', 'RF_FEATURES', 'IMAGE', 'command', 'inspect', 'save',
                 'sha', 'protocol', 'identities', 'load_base', 'asset_check', 'Signals']:
        setattr(fake_support, name, None)
    runtime = types.ModuleType('runtime'); runtime.Session = runtime.Actor = runtime.Reporter = object
    driver = types.ModuleType('input_driver'); driver.Driver = object
    atomic = types.ModuleType('atomic_io'); atomic.set_qps = None
    clock = types.ModuleType('clock_guard'); clock.inspect_latencies = None
    with patch.dict(sys.modules, {'support': fake_support, 'runtime': runtime, 'input_driver': driver,
        'atomic_io': atomic, 'clock_guard': clock, 'fcntl': types.ModuleType('fcntl')}):
        info = importlib.util.spec_from_file_location('_tau_engine_fixture', HERE/'case_engine.py')
        module = importlib.util.module_from_spec(info); info.loader.exec_module(module)
        assert callable(module.run_case)
    checks.append('counter-only control and mocked Linux engine import;no CPUutilization/QPS/P99 decision input')
    print(json.dumps({'passed': True, 'hardware_access': False, 'checks_count': len(checks), 'checks': checks}, indent=2))


if __name__ == '__main__':
    check()
