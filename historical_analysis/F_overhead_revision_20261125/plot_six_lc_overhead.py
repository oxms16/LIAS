"""Six-application Alone/Co request-latency boxplots at IEEE column width.

Figure contract: show the measured latency distributions under no monitoring
and full LIAS monitoring, stratified by application in the original order.
Structural adaptation: six equal panels, green/orange boxes, independent scales.
Each box pools all measurement requests from three arrival-seed runs; no trimming.
Box = Q1--Q3, line = median, whiskers = observed extremes inside 1.5 IQR.
Outlier symbols are hidden as in the original figure; all requests remain in
the distribution statistics and P99. No inferential test or confidence interval.
"""
import csv
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
SKILL = Path.home() / '.codex/skills/nature-figure/scripts'
sys.path.insert(0, str(SKILL))
from audit_panel_alignment import require_matplotlib_panel_alignment

old = json.loads((HERE.parent / 'F_overhead_revision_20261124/request_distribution_stats.json').read_text(encoding='utf-8-sig'))
new = json.loads((HERE / 'new_three_request_distributions.json').read_text(encoding='utf-8-sig'))
new_records = json.loads((HERE / 'new_F27_verified_records.json').read_text(encoding='utf-8-sig'))
summary = json.loads((HERE / 'F54_combined_statistics.json').read_text())
assert {r['case']: r['raw_sha256'] for r in new['runs']} == {
    r['files']['summary.json']['case']['id']: r['files']['audit.json']['latency_sha256'] for r in new_records['runs']}
combined = {'groups': old['groups'] + new['groups'], 'runs': old['runs'] + new['runs']}
assert len(combined['runs']) == 54 and len({r['case'] for r in combined['runs']}) == 54
assert {r['case'] for r in combined['runs']} == {r['case'] for r in summary['runs']}
assert len(combined['groups']) == 18
for group in combined['groups']:
    matching = [r for r in combined['runs'] if (r['application'], r['variant']) == (group['application'], group['variant'])]
    assert {r['seed'] for r in matching} == {6601, 6603, 6605}
    assert sum(r['requests'] for r in matching) == group['requests']
combined['run_count'] = len(combined['runs'])
combined['request_count'] = sum(r['requests'] for r in combined['runs'])
(HERE / 'six_lc_request_distributions.json').write_text(json.dumps(combined, indent=2), encoding='utf-8')
with (HERE / 'six_lc_boxplot_source.csv').open('w', encoding='utf-8-sig', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=list(combined['groups'][0]))
    writer.writeheader()
    writer.writerows(combined['groups'])

groups = {(g['application'], g['variant']): g for g in combined['groups']}
apps = ['xapian', 'img-dnn', 'specjbb', 'masstree', 'moses', 'login']
titles = ['Xapian', 'Img-dnn', 'Specjbb', 'Masstree', 'Moses', 'Login']
limits = {'xapian': (0, 3.05), 'img-dnn': (0.5, 2.05), 'specjbb': (0, .65),
          'masstree': (.2, .75), 'moses': (0, 4.45), 'login': (.2, .9)}
ticks = {'xapian': [0, 1, 2, 3], 'img-dnn': [.5, 1, 1.5, 2], 'specjbb': [0, .2, .4, .6],
         'masstree': [.2, .4, .6], 'moses': [0, 2, 4], 'login': [.2, .4, .6, .8]}
plt.rcParams.update({
    'font.family': 'sans-serif', 'font.sans-serif': ['Arial', 'DejaVu Sans'],
    'font.size': 5.7, 'axes.titlesize': 6.8, 'axes.labelsize': 6.8,
    'xtick.labelsize': 5.7, 'ytick.labelsize': 5.7,
    'axes.linewidth': .6, 'svg.fonttype': 'none', 'pdf.fonttype': 42,
    'savefig.facecolor': 'white',
})
fig, axes = plt.subplots(1, 6, figsize=(3.50, 1.40))
fig.subplots_adjust(left=.103, right=.995, bottom=.26, top=.77, wspace=.65)
selected = []
for app, title, ax in zip(apps, titles, axes):
    boxes = []
    for variant, label in [('off', 'Alone'), ('full', 'Co')]:
        g = groups[(app, variant)]
        assert limits[app][0] < g['whislo_ms'] <= g['q1_ms'] <= g['median_ms'] <= g['q3_ms'] <= g['whishi_ms'] < limits[app][1]
        selected.append(g)
        boxes.append({'label': label, 'q1': g['q1_ms'], 'med': g['median_ms'], 'q3': g['q3_ms'],
                      'whislo': g['whislo_ms'], 'whishi': g['whishi_ms'], 'fliers': []})
    marks = ax.bxp(boxes, showfliers=False, patch_artist=True, widths=.70,
                   boxprops={'edgecolor': '#565656', 'linewidth': .6},
                   medianprops={'color': '#565656', 'linewidth': .65},
                   whiskerprops={'color': '#565656', 'linewidth': .6},
                   capprops={'color': '#565656', 'linewidth': .6})
    for patch, color in zip(marks['boxes'], ['#72B6A1', '#E99675']):
        patch.set_facecolor(color)
    ax.set_title(title, pad=4)
    ax.set_ylim(*limits[app])
    ax.set_yticks(ticks[app], [format(t, 'g') for t in ticks[app]])
    ax.tick_params(axis='x', length=2, pad=2)
    ax.tick_params(axis='y', length=2, pad=1.5)
    if app == 'xapian':
        ax.set_ylabel('Latency (ms)', labelpad=3)
assert len(selected) == 12
base = HERE / 'overhead_six_lc_current'
fig.canvas.draw()
require_matplotlib_panel_alignment(fig, json_out=str(base) + '.alignment.json',
                                  overlay_svg=str(base) + '.alignment.svg',
                                  tolerance_pt=1.5, gutter_tolerance_pt=1.5, strict=True)
fig.savefig(str(base) + '.pdf')
fig.savefig(str(base) + '.svg')
fig.savefig(str(base) + '.png', dpi=600)
fig.savefig(str(base) + '.tiff', dpi=600)
plt.close(fig)
notes = {
    'contract': 'Original-style descriptive request latency distributions for all six LC applications.',
    'archetype': 'Quantitative grid; application-stratified comparisons under the requested original layout.',
    'final_size_inches': [3.50, 1.40],
    'application_order': apps,
    'mapping': 'Off -> Alone; Full -> Co; third latency column converted from nanoseconds to milliseconds.',
    'source_runs_all_configurations': combined['run_count'],
    'source_requests_all_configurations': combined['request_count'],
    'displayed_runs': 36,
    'displayed_requests': sum(g['requests'] for g in selected),
    'intermediate_configuration': 'EIE+A+RF retained in source tables; the requested main figure compares Off and Full.',
    'statistics': 'Pooled requests across three runs per box; Q1--Q3 and median; Tukey 1.5 IQR whiskers. No significance tests or confidence intervals.',
    'outlier_markers_hidden': sum(g['hidden_outlier_markers'] for g in selected),
    'requests_excluded_from_selected_group_statistics': 0,
    'run_replication': 'Three arrival-seed runs per application/configuration; request count is not an independent run count.',
    'latency_scales': 'Independent y-axis ranges match application latency magnitudes; common units are milliseconds.',
    'manuscript_status': 'Figure proposal for review; no manuscript or Overleaf changes.'
}
(HERE / 'six_lc_figure_notes.json').write_text(json.dumps(notes, indent=2), encoding='utf-8')
print(json.dumps({k: notes[k] for k in ['displayed_runs', 'displayed_requests', 'source_runs_all_configurations', 'source_requests_all_configurations']}))
