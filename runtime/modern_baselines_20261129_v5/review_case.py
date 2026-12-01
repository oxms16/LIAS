"""Read-only independent raw-data checks before advancing the batch."""
import json
from pathlib import Path
import joblib
import numpy as np

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def review(folder):
    from perf_frames import PerfFrames
    result = read(folder / 'summary.json')
    case = read(folder / 'case.json')
    rows = np.fromfile(folder / 'captured/lats.bin', dtype=np.uint64).reshape(-1, 3)
    prefix = case['qps_trace'][0][1] * case['precondition_seconds']
    measured = rows[prefix:]
    checks = dict(raw_request_count=len(rows) == result['requests'],
                  raw_measurement_count=len(measured) == result['measurement_requests'],
                  raw_p99=bool(len(measured)) and abs(float(np.percentile(measured[:, 2], 99))/1e6-result['pooled_p99_ms']) < 1e-9,
                  restoration=read(folder/'restoration.json').get('passed') is True,
                  cleanup=not read(folder/'restoration.json').get('cleanup_errors'))
    stored = [json.loads(line) for line in (folder/'frames.jsonl').read_text().splitlines() if line.strip()]
    count = 0
    for segment in read(folder/'sessions.json'):
        raw = PerfFrames(folder/segment['folder']/'events.txt', segment['events'], 10.).poll()
        recorded = [f for f in stored if f['segment'] == segment['segment']]
        assert len(raw) == len(recorded), ('perf frame count', segment['folder'], len(raw), len(recorded))
        for a, b in zip(raw, recorded):
            assert a['perf_seconds'] == b['perf_seconds'] and a['events'] == b['events']
        count += len(raw)
    checks['raw_perf_counts'] = True
    rf_rows = read(folder/'RF_results.json')
    if rf_rows:
        forest = joblib.load(ROOT/'runtime_source/models'/case['application']/'RF_candidate.joblib')
        for row in rf_rows:
            x = np.array([row['input_vector']])
            assert int(forest.predict(x)[0]) == row['prediction']
            assert np.allclose(forest.predict_proba(x)[0], row['probabilities'], atol=1e-12, rtol=1e-12)
    checks['original_sklearn_RF'] = True
    reports = {r['id']: r for r in read(folder/'reports.json')}
    if case['method'] != 'Lias':
        from baseline_policy import Baseline
        policy = Baseline(case['method'], case['seed'])
        cores, ways = 3, 8
        for row in read(folder/'decisions.json'):
            feedback = reports[row['report_id']]['p99_ms']
            assert feedback == row['feedback']
            output = policy.observe(feedback, cores, ways)
            assert (output['target_cores'], output['target_ways']) == (row['target_cores'], row['target_ways'])
            cores, ways = output['target_cores'], output['target_ways']
        checks['baseline_feedback_replay'] = True
    events = read(folder/'driver_events.json')
    checks['event_count'] = len(events) == len(case['events'])
    for event in events:
        assert event['kind'] in ('qps', 'pressure_start', 'pressure_stop')
        if event['kind'] == 'pressure_stop':
            state = read(folder/('pressure_'+event['pressure']+'_before_stop.json'))['State']
            assert state['Running'] and not state['OOMKilled']
    checks['pressure_alive_until_stop'] = True
    assert all(checks.values()), checks
    return dict(passed=True, checks=checks, raw_perf_frames=count, original_RF_predictions=len(rf_rows),
                raw_requests=len(rows), measurement_requests=len(measured))
