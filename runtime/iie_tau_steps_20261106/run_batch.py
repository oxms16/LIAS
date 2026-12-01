"""Explicit live batches; the twentyfour-run stage requires new hardware qualification."""
import argparse
import json
from pathlib import Path
from design import HERE, ROOT, cases, parameters, save


def run(args):
    import contextlib
    import fcntl
    from support import identities, calibration, prerequisite, state, require_idle, load_base
    from case_engine import run_case
    qualification = None
    if args.phase == 'evaluation':
        from verify_ready import verify
        qualification = verify()
    frozen, lineage, previous = identities(), calibration(), prerequisite()
    selected = cases(args.phase)
    root = args.out.resolve()
    completed = []
    with contextlib.ExitStack() as stack:
        for path in [ROOT/'xapian_experiment.lock', HERE/'acquisition.lock']:
            lock = stack.enter_context(path.open('a'))
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = state()
        require_idle(before)
        root.mkdir(parents=True, exist_ok=False)
        save(root/'protocol.json', {**parameters(), 'phase': args.phase, 'cases': selected, 'tau': lineage['tau']})
        save(root/'manifest.json', {'source_identities': frozen['inherited']['shared']['core'],
                                   'closedloop_sources': frozen, 'calibration': lineage, 'prerequisites': previous,
                                   'qualification': qualification})
        save(root/'state_before.json', before)
        try:
            for c in selected:
                if identities() != frozen:
                    raise RuntimeError('Source changed during experiment')
                save(root/'progress.json', {'running': c['id'], 'completed': len(completed), 'planned': len(selected)})
                result = run_case(root, c, parameters(c), lineage['tau'], load_base(), frozen)
                completed.append(result)
                if result['status'] != 'passed':
                    raise RuntimeError('Technical failure retained;stop without automatic retry')
        finally:
            after = state()
            restored = after == before and identities() == frozen
            save(root/'final_state_audit.json', {'passed': restored, 'after': after})
            summary = {'planned': len(selected), 'completed': len(completed),
                       'passed': sum(r['status'] == 'passed' for r in completed),
                       'all_passed': len(completed) == len(selected) and all(r['status'] == 'passed' for r in completed) and restored}
            save(root/'batch_summary.json', summary)
            save(root/'progress.json', {**summary, 'running': None})
        if not restored:
            raise RuntimeError('Outer resource/file/source restoration failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['preflight', 'evaluation'], default='evaluation')
    parser.add_argument('--describe', action='store_true')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.describe:
        selected = cases(args.phase)
        print(json.dumps({'plan_only': True, 'phase': args.phase, 'cases': selected,
                          'measurement_request_budget': sum(600*c['switch_seconds']+c['high_qps']*c['high_seconds'] for c in selected)}, indent=2))
    elif args.execute and args.out is not None:
        run(args)
    else:
        parser.error('Use --describe or explicit --execute with a new --out directory')
