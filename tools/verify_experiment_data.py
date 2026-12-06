"""Read-only checks of published measured inputs and frozen predictions."""
import csv
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    manifest = load(ROOT / 'provenance/experiment_data_update_20261206.json')
    for row in manifest['files']:
        assert hashlib.sha256((ROOT / row['path']).read_bytes()).hexdigest() == row['sha256'], row['path']
    base = ROOT / 'data/classifier_comparison_20261205'
    runs = load(base / 'prospective_v1/final_snapshot.json')['runs']
    assert len(runs) == 72 and sum(len(r['samples']) for r in runs) == 2160
    with (base / 'final_results/predictions.csv').open(encoding='utf-8-sig', newline='') as f:
        published = {(r['case'], r['model'], int(r['frame'])): int(r['pred']) for r in csv.DictReader(f)}
    checked = 0
    with threadpool_limits(limits=1):
        for meta in load(base / 'prospective_v1/models_frozen.json'):
            path = base / 'prospective_v1' / meta['file'].replace('\\', '/')
            assert hashlib.sha256(path.read_bytes()).hexdigest() == meta['sha256']
            model = joblib.load(path)
            for run in runs:
                if run['application'] != meta['application']:
                    continue
                assert run['feature_order'] == meta['features']
                predictions = model.predict(np.asarray([s['input'] for s in run['samples']], dtype=float))
                for sample, prediction in zip(run['samples'], predictions):
                    assert int(prediction) == published[run['case'], meta['model'], sample['stream_frame_id']]
                    checked += 1
    assert checked == len(published) == 15120
    with (ROOT / 'output/E_all189_20261204/all189_run_values.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len({r['case'] for r in rows}) == 189
    groups = {}
    for row in rows:
        key = (row['application'], row['input'], row['seed'])
        assert row['mode'] not in groups.setdefault(key, set())
        groups[key].add(row['mode'])
    assert len(groups) == 63 and all(v == {'B', 'I', 'C'} for v in groups.values())
    print(json.dumps({'hashed_files': len(manifest['files']), 'classifier_predictions_verified': checked,
                      'joint_runs': len(rows), 'joint_triplets': len(groups), 'hardware_executed': False}))


if __name__ == '__main__':
    main()
