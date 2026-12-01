"""Explicitly authorized staged execution; inspect once per hour and on exit."""
import argparse
import json
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from common import HERE, read, save
from run import plan, source_identity
from supervise import supervise, wait_for_runner


def run(root, applications=None):
    if root.exists():
        raise FileExistsError('Execution root must be new; never overwrite attempts')
    root.mkdir(parents=True)
    wanted = applications or list(read(HERE / 'applications.json'))
    stages = []
    def status(state, phase, **extra):
        save(root / 'status.json', {'state': state, 'phase': phase, 'inspection_seconds': 3600,
            'observed_utc': datetime.now(timezone.utc).isoformat(), 'stages_completed': stages, **extra})
    def command(name, arguments):
        log_path = root / (name + '.log')
        status('running', name, log=str(log_path))
        with log_path.open('w') as log:
            child = subprocess.Popen([sys.executable, *map(str, arguments)], cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
            def inspect():
                status('running', name, pid=child.pid, log=str(log_path))
                with (root / 'hourly_checks.jsonl').open('a') as stream:
                    stream.write(json.dumps({'phase': name, 'pid': child.pid, 'observed_unix': time.time(),
                        'inspection_seconds': 3600}) + '\n')
            try:
                code = wait_for_runner(child, inspect, 3600)
            except BaseException:
                if child.poll() is None:
                    import signal
                    child.send_signal(signal.SIGINT)
                    child.wait()
                raise
        if code:
            raise RuntimeError(f'{name} failed with exit {code}; original log retained: {log_path}')
        stages.append(name)
    def qualify(name, rows):
        matrix = root / (name + '_input.json')
        save(matrix, {'rows': rows})
        out = root / (name + '_technical')
        command(name + '_technical', [HERE / 'run.py', 'run', '--resolved-input', matrix,
            '--phase', 'technical', '--out', out])
        q = out / 'technical_qualification.json'
        if not read(q)['passed']:
            raise RuntimeError('Technical qualification did not pass: ' + str(q))
        return q
    def formal(name, rows, qualification):
        out = root / (name + '_watch')
        status('running', name, watch_status=str(out / 'watch_status.json'))
        code = supervise(rows, out, qualification, max_retries=2, poll_seconds=3600)
        if code:
            raise RuntimeError('Supervised stage needs attention: ' + str(out))
        stages.append(name)
        return [out / folder for folder in read(out / 'completed_cases.json').values()]
    save(root / 'authorization.json', {'date': '2026-11-23',
        'user_instruction': 'Previous remote experiments ended; start; inspect once per hour',
        'inspection_seconds': 3600, 'initial_source_identity': source_identity(),
        'applications': wanted,
        'stage_order': ['Login_collection_qualification', 'Login_training_two_seeds', 'Login_PC_selection',
            'six_LC_matched_profile_qualification_and_collection', 'tau_calibration',
            'remaining_matrix_technical_qualification', 'remaining_matrix_formal', 'analysis'],
        'no_performance_or_label_retries': True, 'all_failed_attempts_preserved': True})
    try:
        if 'login' in wanted:
            selection = read(HERE / 'login_selection_matrix.json')['rows']
            q = qualify('login_selection', selection)
            folders = formal('login_training', selection, q)
            command('login_PC_selection', [HERE / 'login_selection.py', 'select', '--events', HERE / 'login_candidate_events.txt',
                '--config', HERE / 'selection_config.json', '--runs', *folders, '--out', root / 'Login_IIE_selection.json', '--freeze'])
            save(root / 'post_Login_source_identity.json', source_identity())
        profiles = plan(['profile'], wanted, {})
        q = qualify('profiles', profiles)
        folders = formal('profiles', profiles, q)
        registry = root / 'calibration_registry.json'
        command('calibration', [HERE / 'calibrate.py', *folders, '--out', registry])
        data = read(registry)
        if not all(p.get('qualified') for p in data['profiles'].values()) or len(data['profiles']) != len(wanted):
            raise RuntimeError('Some independent profiles have no jointly safe level; retain results and stop')
        rows = plan(['B', 'C', 'E', 'F'], wanted, data)
        if any(row['input_blockers'] for row in rows):
            save(root / 'remaining_input_blockers.json', rows)
            raise RuntimeError('Remaining formal inputs not resolved after calibration')
        command('native_assets', [HERE / 'run.py', 'prepare-assets'])
        label = 'remaining' + str(len(rows))
        q = qualify(label, rows)
        formal(label, rows, q)
        command('analysis', [HERE / 'analyze.py', root / (label + '_watch'), '--out', root / 'results.json'])
        status('complete', 'all_stages', result=str(root / 'results.json'))
        return 0
    except BaseException as exc:
        phase = read(root / 'status.json')['phase'] if (root / 'status.json').exists() else 'startup'
        status('needs_attention', phase, failure=repr(exc), traceback=traceback.format_exc())
        print(traceback.format_exc(), flush=True)
        return 2


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--apps', nargs='+', help='Explicit independent subset; Login is collected only if selected')
    args = parser.parse_args()
    raise SystemExit(run(args.out.resolve(), args.apps))
