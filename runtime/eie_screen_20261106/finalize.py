"""Explain the fixed2x2 ablation and render all-cohort development summaries."""
import argparse
import csv
from pathlib import Path

import numpy as np

from screen import HERE, aggregate, event_metrics, load_data, read, replay, save, sha, table


def main(source, out):
    first = read(source/'screen_v1/screen_summary.json')
    second = read(source/'extension_v1/extension_summary.json')
    config = read(HERE/'final_plan.json')
    assert first['plan_sha256'] == sha(HERE/'plan.json')
    assert first['script_sha256'] == second['core_screen_sha256'] == sha(HERE/'screen.py')
    assert second['extension_plan_sha256'] == sha(HERE/'extension_plan.json')
    assert second['script_sha256'] == sha(HERE/'extend.py')
    data, hashes, native = load_data(read(HERE/'plan.json'))
    assert hashes == first['input_sha256'] == second['input_sha256']
    extra = []
    for case in data:
        if case['prefix_only']:
            continue
        rows = replay(case, config['candidate_features'])
        extra.extend(event_metrics(case, 'stalls2_native_ablation', rows, h) for h in [15, 30])
    old_rows = list(csv.DictReader((source/'screen_v1/feature_responses.csv').open(encoding='utf-8')))
    grouped = first['groups']+second['groups']+aggregate(extra)
    out.mkdir(parents=True, exist_ok=False)
    table(out/'stalls2_native_ablation.csv', extra)
    table(out/'all_candidate_groups.csv', grouped)
    # Correlated within-run rows are reduced to per-run estimates before group medians.
    features = list(dict.fromkeys(r['feature'] for r in old_rows))
    conditions = ['normal', 'QPS_only', 'cpu_only', 'cache_only', 'memory_only']
    response = []
    for feature in features:
        for condition in conditions:
            rows = [r for r in old_rows if r['cohort'] == 'old_source24' and r['group'] == condition and r['feature'] == feature]
            assert len(rows) == 3
            values = [float(r['signed_mean']) for r in rows]
            response.append({'feature': feature, 'condition': condition, 'physical_runs': 3,
                             'median_run_signed_mean': float(np.median(values)),
                             'run_min': min(values), 'run_max': max(values)})
    table(out/'original22_group_responses.csv', response)
    selection = {'development_only': True, 'primary_candidate': config,
        'first_summary_sha256': sha(source/'screen_v1/screen_summary.json'),
        'extension_summary_sha256': sha(source/'extension_v1/extension_summary.json'),
        'final_plan_sha256': sha(HERE/'final_plan.json'), 'script_sha256': sha(Path(__file__)),
        'input_files': len(hashes), 'native_formula_frames_reconciled': sum(r['formula_frames'] for r in native),
        'physical_acquisitions': {'old_source': 24, 'fixed_resource': 12, 'censored_prefix_diagnostic': 9},
        'primary_event_horizon': 15, 'secondary_horizon': 30,
        'groups': grouped, 'hardware_workload_launched': False}
    save(out/'selection.json', selection)
    plots(out, grouped, response, features, conditions)
    print(__import__('json').dumps({'passed': True, 'primary_candidate': 'stalls2_per_instruction', 'out': str(out)}))


def plots(out, groups, response, features, conditions):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    names = ['original10', 'without_software3', 'without_smc', 'without_software3_and_smc',
             'original10_per_instruction', 'original10_per_cycle', 'stalls2_native_ablation',
             'stalls2_per_instruction', 'stalls2_per_cycle', 'efficiency3_per_instruction']
    labels = ['Original10', 'Remove software3', 'Remove SMC', 'Remove software3+SMC',
              'Original10 / instructions', 'Original10 / cycles', 'Stalls2 native',
              'Stalls2 / instructions', 'Stalls2 / cycles', 'Efficiency3 / instructions']
    strata = [('old_source24', 3, 'normal', 600), ('old_source24', 3, 'QPS_only', 1800),
              ('old_source24', 3, 'cpu_only', 600), ('old_source24', 3, 'cache_only', 600),
              ('old_source24', 3, 'memory_only', 600)]
    strata += [('fixed_resource12', c, 'QPS_only', q) for c in [3, 4, 5] for q in [1800, 3000]]
    xs = ['Normal\nn=3', 'QPS only\nn=3', 'CPU only\nn=3', 'Cache only\nn=3', 'Memory only\nn=3']
    xs += [f'{c} cores\n{q}QPS,n=2' for c in [3, 4, 5] for q in [1800, 3000]]
    values, text = [], []
    for name in names:
        line, words = [], []
        for cohort, cores, group, qps in strata:
            r = next(r for r in groups if (r['cohort'], r['cores'], r['group'], r['high_qps'], r['candidate'], r['horizon_seconds']) == (cohort, cores, group, qps, name, 15))
            assert r['unknown_runs'] == 0
            line.append(r['confirmed_runs']/r['observed_runs'])
            words.append(f"{r['confirmed_runs']}/{r['observed_runs']}")
        values.append(line); text.append(words)
    fig, ax = plt.subplots(figsize=(16, 7))
    im = ax.imshow(values, vmin=0, vmax=1, cmap='Blues', aspect='auto')
    for i, row in enumerate(values):
        for j, value in enumerate(row):
            ax.text(j, i, text[i][j], ha='center', va='center', color='white' if value > .6 else 'black')
    ax.set_xticks(range(len(xs)), xs, fontsize=9)
    ax.set_yticks(range(len(labels)), labels, fontsize=10)
    ax.axvline(4.5, color='black', linestyle='--')
    ax.axhline(6.5, color='orange', linewidth=1.5)
    ax.set_title('Development replay: confirmed response within15s,with3full post-event frames\n'
                 'Same core EWMA/UCL/k3 rule; each detector has its own UCL; counts are physical runs')
    fig.colorbar(im, ax=ax, label='Fraction with confirmed response (not an overall accuracy)')
    fig.tight_layout(); fig.savefig(out/'candidate_responses.png', dpi=150); fig.savefig(out/'candidate_responses.pdf');plt.close(fig)
    matrix = np.array([[next(r['median_run_signed_mean'] for r in response if r['feature'] == f and r['condition'] == c) for c in conditions] for f in features])
    transformed = np.sign(matrix)*np.log1p(np.abs(matrix))
    limit = max(abs(transformed.min()), abs(transformed.max()))
    fig, ax = plt.subplots(figsize=(12, 12))
    im = ax.imshow(transformed, cmap='RdBu_r', vmin=-limit, vmax=limit, aspect='auto')
    for i in range(len(features)):
        for j in range(len(conditions)):
            ax.text(j, i, format(matrix[i, j], '.2g'), ha='center', va='center', fontsize=8,
                    color='white' if abs(transformed[i, j]) > limit*.65 else 'black')
    ax.set_yticks(range(len(features)), features, fontsize=8)
    ax.set_xticks(range(5), ['Normal', 'QPS only', 'CPU only', 'Cache only', 'Memory only'])
    ax.set_title('All22 recorded counters: median of3 per-run mean signed deviations\n'
                 'Fixed post-event+2to30s; numbers are native relative deviations,color is signed log1p')
    fig.colorbar(im, ax=ax, label='sign(d)*log(1+abs(d))')
    fig.tight_layout();fig.savefig(out/'all22_feature_responses.png', dpi=150);fig.savefig(out/'all22_feature_responses.pdf');plt.close(fig)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    main(a.source, a.out)
