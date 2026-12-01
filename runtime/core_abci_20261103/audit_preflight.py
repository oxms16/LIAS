"""Read-only audit: raw latency, PMU gates, RF vectors and frozen identities."""
import argparse
import json
import math
import pickle
from collections import Counter
from datetime import datetime
from pathlib import Path
import numpy as np
from be_readiness import sha, save


def audit(root):
    result = json.loads((root/'summary.json').read_text())
    protocol = json.loads((root/'protocol.json').read_text())
    manifest = json.loads((root/'manifest.json').read_text())
    binary = root/'captured/lats.bin'
    data = np.fromfile(binary, dtype=np.uint64)
    original = root/'original_app_files/lats.bin'
    identities = {}
    for path, expected in manifest['source_sha256'].items():
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError('Run source-identity audit on server: '+path)
        identities[path] = sha(p) == expected
    with Path(next(x for x in identities if x.endswith('.pkl'))).open('rb') as f:
        model = pickle.load(f)
    frames = [json.loads(x) for x in (root/'frames.jsonl').read_text().splitlines()]
    parsed = [f for f in frames if f['eligible_roi'] and f['end_seconds'] <= result['LC_exit_seconds']-.5]
    valid = [f for f in parsed if f['valid']]
    rf = json.loads((root/'rf_probe/frames.json').read_text())
    rf_ok = []
    for frame in rf:
        if frame['valid']:
            vector = [[round(frame['events'][event]['count']) for event in manifest['rf_features_order']]]
            rf_ok.append(int(model.predict(np.array(vector))[0]) == frame['rf'])
    floor_rows = [f['signals'].get('floored_features', []) for f in frames if f.get('signals', {}).get('state') == 'baseline_ready']
    records = data.reshape(-1, 3)
    p99 = float(np.percentile(records[:, 2], 99)/1e6)
    state = result['BE_final_state']
    be_duration = (datetime.fromisoformat(state['FinishedAt'].replace('Z', '+00:00'))-
                   datetime.fromisoformat(state['StartedAt'].replace('Z', '+00:00'))).total_seconds()
    checks = {
        'recorded_passed': result['status'] == 'passed' and all(result['checks'].values()),
        'all_sources_unchanged': all(identities.values()),
        'fresh_raw_binary': sha(binary) != sha(original),
        'raw_hash_matches': sha(binary) == result['latency_sha256'],
        'request_count_matches': len(records) == result['requests'],
        'prospective_count_bound': abs(len(records)-protocol['requests']) <= 9,
        'P99_matches': math.isclose(p99, result['pooled_p99_ms'], rel_tol=1e-12, abs_tol=1e-12),
        'RF_real_vectors_replay': len(rf_ok) >= 3 and all(rf_ok),
        'RF_gate': sum(x['valid'] for x in rf)/len(rf) >= .9,
        'PMU_frame_counts_match': len(valid) == result['valid_counter_frames'],
        'PMU_runtime_floor': all(d['runtime_percent'] >= 10 for f in valid for d in f['events'].values()),
        'actions_are_scripted': len(result['actions']) == 2 and all('scripted' in a['reason'] for a in result['actions']),
        'BE_completed': state['ExitCode'] == 0 and not state['OOMKilled'],
    }
    output = {'passed': all(checks.values()), 'checks': checks, 'source_identity_checks': identities,
              'requests': len(records), 'exact_count_match': len(records) == protocol['requests'],
              'pooled_p99_ms': p99, 'RF_valid_frames': len(rf_ok),
              'RF_class_histogram': dict(Counter(x['rf'] for x in rf if 'rf' in x)),
              'ROI_parsed_frames': len(parsed), 'ROI_valid_frames': len(valid),
              'BE_container_started_to_finished_seconds': be_duration,
              'floored_features': floor_rows[0] if floor_rows else None,
              'scope': 'raw/identity/replay checks, not classifier accuracy or policy performance evaluation'}
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Refuse to overwrite an audit')
    result = audit(args.run.resolve())
    save(args.out, result)
    print(json.dumps(result))
    if not result['passed']:
        raise RuntimeError('Read-only audit did not pass')
