"""Job-scoped supervision for an explicitly started, qualified formal batch.

No cron/hosted automation. Preserve attempts; bounded recovery only after verified
cleanup, identical inputs, identical source and successful technical qualification.
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from common import HERE, read, save
from run import plan, source_identity


def recovery_reason(summary, restoration, batch_exit):
    if not batch_exit.get('pmu_restored') or not restoration.get('passed') or restoration.get('cleanup_errors'):
        return None
    failure = summary.get('failure') or {}
    if failure.get('censored_at_deadline'):
        return None
    message = failure.get('message', '')
    if message == 'Main perf session exited while LC active':
        return 'owned_perf_process_exit'
    command = failure.get('command') or []
    read_only = (isinstance(command, list) and command[:2] in (['docker', 'inspect'], ['docker', 'top']))
    read_only = read_only or (isinstance(command, list) and len(command) > 3 and command[:2] == ['docker', 'exec'] and command[3] == 'cat')
    if read_only and failure.get('type') in ('CalledProcessError', 'TimeoutExpired'):
        return 'transient_docker_read_failure'
    # The independent report reader propagates its exception representation.
    if failure.get('type') == 'RuntimeError' and 'TimeoutExpired(' in message and "'docker'" in message and "'cat'" in message:
        return 'transient_report_read_timeout'
    return None


def record(root, kind, **detail):
    row = {'observed_utc': datetime.now(timezone.utc).isoformat(), 'kind': kind, **detail}
    with (root / 'watch_events.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row


def wait_for_runner(process, inspect_status, poll_seconds):
    """Inspect at the requested cadence; an exit notification wakes the wait early."""
    while True:
        inspect_status()
        try:
            return process.wait(timeout=poll_seconds)
        except subprocess.TimeoutExpired:
            continue


def supervise(rows, root, qualification, max_retries=2, poll_seconds=3600):
    if poll_seconds not in (1800, 3600):
        raise ValueError('Inspection interval must be 30 or 60 minutes')
    if root.exists():
        raise FileExistsError('Supervision directory must be new; original attempts are never overwritten')
    if not rows or any(row['input_blockers'] for row in rows):
        raise ValueError('Resolve all selected inputs before starting supervision')
    frozen = source_identity()
    q = read(qualification)
    if not q.get('passed') or q['source_identity'] != frozen:
        raise ValueError('A matching technical qualification is required before formal supervision')
    root.mkdir(parents=True)
    save(root / 'supervision_plan.json', {'rows': rows, 'source_identity': frozen, 'qualification': str(qualification),
        'poll_seconds': poll_seconds, 'max_engineering_retries_per_case': max_retries,
        'user_authorization': 'Wait for explicit start signal; engineering recovery permitted; no algorithm/parameter changes',
        'non_retryable': ['poor_performance', 'wrong_RF_label', 'LC_or_BE_deadline', 'native_work_failure',
                          'PMU_validity_or_coverage_failure', 'input_mismatch', 'source_change', 'restoration_failure', 'unknown_error']})
    completed, retries, attempts = {}, {}, []
    segment_number = 0
    while len(completed) < len(rows):
        if source_identity() != frozen:
            record(root, 'needs_attention', reason='Source changed; stop and requalify before any continuation')
            return 2
        pending = [row for row in rows if row['case']['id'] not in completed]
        segment_number += 1
        input_file = root / f'segment_{segment_number:03d}.input.json'
        segment = root / f'segment_{segment_number:03d}'
        save(input_file, {'rows': pending})
        command = [sys.executable, str(HERE / 'run.py'), 'run', '--resolved-input', str(input_file),
                   '--phase', 'evaluation', '--qualification', str(qualification), '--out', str(segment)]
        record(root, 'segment_start', segment=segment.name, remaining=len(pending))
        with (root / f'segment_{segment_number:03d}.log').open('w') as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            try:
                def inspect_status():
                    status = read(segment / 'batch_status.json') if (segment / 'batch_status.json').exists() else {}
                    save(root / 'watch_status.json', {'state': 'running', 'supervised_pid': process.pid,
                        'segment': segment.name, 'completed_previous_segments': len(completed),
                        'total_cases': len(rows), 'runner_status': status,
                        'observed_utc': datetime.now(timezone.utc).isoformat()})
                wait_for_runner(process, inspect_status, poll_seconds)
            except BaseException:
                # Cancel the owned runner; it retains its lease until its worker
                # has captured data and restored hardware. Never stack a restart.
                if process.poll() is None:
                    import signal
                    process.send_signal(signal.SIGINT)
                    while process.poll() is None:
                        time.sleep(.2)
                record(root, 'supervision_cancelled', segment=segment.name)
                raise
        ids = read(segment / 'completed.json') if (segment / 'completed.json').exists() else []
        for case_id in ids:
            folder = segment / case_id
            assert read(folder / 'summary.json')['status'] == 'passed' and read(folder / 'audit.json')['passed']
            if case_id in completed:
                raise RuntimeError('A completed formal case was repeated unexpectedly')
            completed[case_id] = folder.relative_to(root).as_posix()
        save(root / 'completed_cases.json', completed)
        if process.returncode == 0:
            if set(ids) != {row['case']['id'] for row in pending} or not read(segment / 'exit.json').get('complete'):
                record(root, 'needs_attention', reason='Runner returned success without a complete audited case list')
                return 2
            continue
        remaining = [row for row in rows if row['case']['id'] not in completed]
        failed = remaining[0]['case']['id']
        folder = segment / failed
        summary = read(folder / 'summary.json') if (folder / 'summary.json').exists() else {}
        restoration = read(folder / 'restoration.json') if (folder / 'restoration.json').exists() else {}
        exit_info = read(segment / 'exit.json') if (segment / 'exit.json').exists() else {}
        reason = recovery_reason(summary, restoration, exit_info)
        attempts.append({'case': failed, 'folder': str(folder), 'engineering_reason': reason,
                         'failure': summary.get('failure'), 'runner_returncode': process.returncode})
        save(root / 'failed_attempts.json', attempts)
        if reason is None or retries.get(failed, 0) >= max_retries or source_identity() != frozen:
            event = record(root, 'needs_attention', case=failed, reason=reason or 'No predefined safe recovery',
                           attempts=retries.get(failed, 0) + 1, failed_folder=str(folder))
            save(root / 'watch_status.json', {'state': 'needs_attention', **event})
            return 2
        retries[failed] = retries.get(failed, 0) + 1
        record(root, 'engineering_recovery', case=failed, reason=reason, retry=retries[failed],
               action='Recreate owned collector/reader via a fresh run after verified restoration; preserve original seed/input')
        # This sleep is only a short service settling interval, not a schedule.
        time.sleep(5)
    save(root / 'watch_status.json', {'state': 'complete', 'completed': len(completed), 'failed_attempts_retained': len(attempts)})
    record(root, 'complete', completed=len(completed), failed_attempts_retained=len(attempts))
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stages', nargs='+', default=['B', 'C', 'E', 'F'])
    parser.add_argument('--apps', nargs='+')
    parser.add_argument('--registry', type=Path)
    parser.add_argument('--qualification', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--poll-seconds', type=int, choices=[1800, 3600], default=3600)
    parser.add_argument('--max-retries', type=int, choices=[0, 1, 2], default=2)
    args = parser.parse_args()
    rows = plan(args.stages, args.apps, read(args.registry) if args.registry else {})
    raise SystemExit(supervise(rows, args.out.resolve(), args.qualification.resolve(), args.max_retries, args.poll_seconds))
