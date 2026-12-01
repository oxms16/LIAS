"""Combine the two completed F27 batches using one within-seed cost definition."""
import csv
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
old = json.loads((HERE.parent / 'F_overhead_revision_20261124/verified_server_records.json').read_text(encoding='utf-8-sig'))
new = json.loads((HERE / 'new_F27_verified_records.json').read_text(encoding='utf-8-sig'))
rows = []
for batch, items in [('prior_F27', old['runs']), ('new_F27', new['runs'])]:
    for item in items:
        files = item if batch == 'prior_F27' else item['files']
        s, a, p = [files[x] for x in ['summary.json', 'audit.json', 'effective_protocol.json']]
        c = s['case']
        assert s['status'] == 'passed' and a['passed'] and files['restoration.json']['passed']
        assert c['stage'] == 'F' and len(c['qps_trace']) == 1 and c['BE'] is None and not s['actions']
        assert c['end_seconds'] == 120 and c['warmup_seconds'] == 15
        before, after = s['initial_usage'], s['final_usage']
        cpu = sum(after[k] - before[k] for k in before if k.endswith('_seconds'))
        duration = s['LC_exit_seconds'] - s['ROI_seconds']
        rows.append(dict(batch=batch, case=c['id'], application=c['application'], variant=c['variant'], seed=c['seed'],
                         cores=p['application']['cores'], ways=p['application']['ways'], QPS=c['qps_trace'][0][1],
                         EIE_PC_count=len(p['application']['eie_features']), IIE_PC_count=len(p['application']['iie_features']),
                         P99_ms=s['pooled_p99_ms'], CPU_seconds=cpu, duration_seconds=duration,
                         CPU_pct_one_core=cpu / duration * 100, RSS_MiB=after['runner_peak_rss_bytes'] / 2**20,
                         RF_calls=s['RF_calls'], policy_version=p['policy_version'], folder=item['folder']))
assert len(rows) == 54 and len({r['case'] for r in rows}) == 54
by_case = {(r['application'], r['variant'], r['seed']): r for r in rows}
pairs = []
for r in rows:
    if r['variant'] == 'off':
        continue
    off = by_case[(r['application'], 'off', r['seed'])]
    assert (r['cores'], r['ways'], r['QPS']) == (off['cores'], off['ways'], off['QPS'])
    pairs.append(dict(application=r['application'], variant=r['variant'], seed=r['seed'],
                      P99_delta_ms=r['P99_ms'] - off['P99_ms'], P99_change_pct=(r['P99_ms'] / off['P99_ms'] - 1) * 100,
                      extra_CPU_percentage_points=r['CPU_pct_one_core'] - off['CPU_pct_one_core'],
                      extra_RSS_MiB=r['RSS_MiB'] - off['RSS_MiB'], RF_calls=r['RF_calls']))
groups = []
for app in ['xapian', 'img-dnn', 'moses', 'masstree', 'specjbb', 'login']:
    for variant in ['EIE+A+RF', 'full']:
        part = [r for r in pairs if (r['application'], r['variant']) == (app, variant)]
        assert {r['seed'] for r in part} == {6601, 6603, 6605}
        group = dict(application=app, variant=variant, pairs=3)
        for k in ['P99_delta_ms', 'P99_change_pct', 'extra_CPU_percentage_points', 'extra_RSS_MiB']:
            group['median_' + k] = median(r[k] for r in part)
        group['RF_calls_total'] = sum(r['RF_calls'] for r in part)
        group['P99_delta_ms_min'] = min(r['P99_delta_ms'] for r in part)
        group['P99_delta_ms_max'] = max(r['P99_delta_ms'] for r in part)
        group['P99_change_pct_max'] = max(r['P99_change_pct'] for r in part)
        groups.append(group)
for expected in new['F_costs']['groups']:
    found = next(g for g in groups if (g['application'], g['variant']) == (expected['application'], expected['variant']))
    for our_key, their_key in [('median_P99_change_pct','median_P99_change_pct'), ('median_extra_CPU_percentage_points','median_extra_runner_CPU_pct_one_core'), ('median_extra_RSS_MiB','median_extra_RSS_MiB')]:
        assert abs(found[our_key] - expected[their_key]) < 1e-9, (found, expected)
result = dict(runs=rows, pairs=pairs, groups=groups, additional_CPU_definition='100 * (active whole-case runner+reaped CLI/perf CPU / active measured LC wall seconds - same-seed Off CPU / Off measured LC wall seconds)',
              additional_RSS_definition='Active worker peak RSS minus same-seed Off worker peak RSS, in MiB; shared pages are not deduplicated.',
              qualification='Fixed resources, no BE, no actions or post-action learning. Natural RF call rates; no high-trigger-load extrapolation.',
              new_batch_recomputed_groups_match=True)
(HERE / 'F54_combined_statistics.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
for name, records in [('F54_run_metrics.csv', rows), ('F54_paired_metrics.csv', pairs), ('F54_group_metrics.csv', groups)]:
    with (HERE / name).open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0])); writer.writeheader(); writer.writerows(records)
for g in groups:
    if g['variant'] == 'full':print(json.dumps(g))
full = [r for r in pairs if r['variant'] == 'full']
print('FULL_ALL_18_ABSOLUTE_P99_RANGE_MS', min(r['P99_delta_ms'] for r in full), max(r['P99_delta_ms'] for r in full))
print('FULL_ALL_18_RELATIVE_P99_RANGE_PCT', min(r['P99_change_pct'] for r in full), max(r['P99_change_pct'] for r in full))
print('POLICY_VERSIONS', sorted({r['policy_version'] for r in rows}))
print('NEW_SUMMARY_MATCH', result['new_batch_recomputed_groups_match'])
