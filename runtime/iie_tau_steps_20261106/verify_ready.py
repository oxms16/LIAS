"""New8case qualification must exercise smoothing and ratio actuation paths."""
import argparse
from pathlib import Path
from design import HERE, read, save, sha, validate_cases


def qualify(root):
    from support import identities, calibration, prerequisite
    from audit_batch import audit
    result = audit(root)
    p = read(root/'protocol.json')
    if p['phase'] != 'preflight':
        raise RuntimeError('Separate hardware-check phase required')
    validate_cases(p['cases'], 'preflight')
    summaries, repeated, ratio_multiple, smoothed = {}, False, False, set()
    for c in p['cases']:
        path = root/c['id']/'summary.json'
        r = read(path)
        if not r['actions']:
            raise RuntimeError('Hardware qualification must exercise a physical action for each policy/load')
        if c['strategy'] == 'S0':
            repeated |= len(r['actions']) >= 2
        elif not any(len(e['fit']) == p['closedloop_spec']['fit_frames'] for e in r['policy_parameters']['epochs']):
            raise RuntimeError('Each adaptive policy/load must exercise a full fitting epoch')
        if c['strategy'] == 'S4':
            ratio_multiple |= any(a['iie_cpu_step'] > 1 and a['ratio_status'] == 'positive_ratio_half_up' for a in r['actions'])
        if c['strategy'] == 'S3':
            if any(u['kind'] == 'future_smooth' for e in r['policy_parameters']['epochs'] for u in e['tau_updates']):
                smoothed.add(c['high_qps'])
        summaries[c['id']] = {'path': str(path), 'sha256': sha(path)}
    if not repeated:
        raise RuntimeError('Hardware check has not exercised S0 scaling beyond4cores;retain check as incomplete qualification')
    if not ratio_multiple or smoothed != {1800, 3000}:
        raise RuntimeError('Ratio multi-core action and both smoothing loads must be exercised;no QoS ranking criterion')
    out = HERE/'readiness.json'
    if out.exists():
        raise FileExistsError('Preserve previous qualification')
    save(out, {'source_identities': identities(), 'calibration': calibration(), 'prerequisites': prerequisite(),
               'runs': summaries, 'audit_path': str(root/'read_only_audit.json'),
               'audit_sha256': sha(root/'read_only_audit.json'), 'totals': result['totals'],
               'scope': 'Technical path exercise only;no latency/strategy-ranking requirement. All attempts retained.'})


def verify():
    from support import identities, calibration, prerequisite, require_idle, state
    record = read(HERE/'readiness.json')
    if (record['source_identities'] != identities() or record['calibration'] != calibration()
            or record['prerequisites'] != prerequisite()):
        raise RuntimeError('New hardware qualification no longer matches source/calibration/prerequisites')
    if sha(record['audit_path']) != record['audit_sha256'] or not read(record['audit_path'])['passed']:
        raise RuntimeError('Hardware audit changed or failed')
    from design import cases
    if set(record['runs']) != {c['id'] for c in cases('preflight')}:
        raise RuntimeError('Missing policy/load qualification')
    for item in record['runs'].values():
        r = read(item['path'])
        if sha(item['path']) != item['sha256'] or r['status'] != 'passed' or not all(r['checks'].values()):
            raise RuntimeError('Hardware summary changed or failed')
    require_idle(state())
    return {'qualification_sha256': sha(HERE/'readiness.json')}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--qualify', type=Path)
    args = parser.parse_args()
    if args.qualify:
        qualify(args.qualify.resolve())
    print(__import__('json').dumps({'passed': True, **verify()}))
