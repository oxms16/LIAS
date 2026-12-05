"""Six RF confusion matrices in the original figure's single-row style."""

from pathlib import Path
import csv
import hashlib
import json
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
SCRIPTS = Path.home() / '.codex' / 'skills' / 'nature-figure' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment

EXISTING = ROOT / 'TPDS_\u5e08\u5144\u6bd5\u8bbe/revision\u51c6\u5907/\u5b9e\u9a8c\u8bb0\u5f55/20261123_Fig12_RF\u4e09\u5e94\u7528\u590d\u9a8c/results.json'
FRESH = ROOT / '\u6b63\u5f0fD36\u7ed3\u679c\u4e0e\u6570\u636e\u5904\u7406_20261128.md'
CLASSES = ['No stress', 'CPU', 'Cache', 'Memory']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_data():
    existing = json.loads(EXISTING.read_text(encoding='utf-8-sig'))
    report = FRESH.read_text(encoding='utf-8-sig')
    assert existing['class_order'] == CLASSES
    groups = [existing['xapian_known36'], *existing['xapian_configuration48'].values()]
    pooled = np.sum([g['confusion'] for g in groups], axis=0)
    assert sum(g['n'] for g in groups) == 2813
    assert sum(g['correct'] for g in groups) == 2492
    assert sum(g['physical_runs'] for g in groups) == 84

    # The report specifies 90 observations per true class, every class recall,
    # all 88 errors, and that 87 errors interchange No stress/Cache while the
    # sole other error is Specjbb Cache -> Memory. These statements uniquely
    # determine the three matrices below. No individual predictions are invented.
    assert '90 scored inputs per class' in report
    assert '87 of the remaining 88 errors confuse normal execution and cache stress' in report
    assert 'The other error classifies Specjbb cache stress as memory stress' in report
    assert '22/90 normal inputs are classified as cache stress; 40/90 cache inputs as normal' in report

    covered = existing['xapian_configuration48']['1800/4/8']
    assert covered['n'] == 402 and covered['correct'] == 398
    panels = [
        dict(app='Xapian', matrix=covered['confusion'], n=402, correct=398, runs=12,
             source='previously specified covered configuration: 1800 QPS, 4 CPU cores, 8 LLC ways'),
        dict(app='Moses', matrix=existing['figure_panels']['moses']['confusion'],
             n=320, correct=313, runs=4, source='existing independent runs'),
        dict(app='Img-dnn', matrix=existing['figure_panels']['img-dnn']['confusion'],
             n=172, correct=171, runs=4, source='existing held-out runs'),
        dict(app='Masstree', matrix=[[90,0,0,0],[0,90,0,0],[4,0,86,0],[0,0,0,90]],
             n=360, correct=356, runs=12, source='fresh D36, adapted RF', macro_f1_expected=0.9889),
        dict(app='Specjbb', matrix=[[88,0,2,0],[0,90,0,0],[19,0,70,1],[0,0,0,90]],
             n=360, correct=338, runs=12, source='fresh D36, adapted RF', macro_f1_expected=0.9380),
        dict(app='Login', matrix=[[68,0,22,0],[0,90,0,0],[40,0,50,0],[0,0,0,90]],
             n=360, correct=298, runs=12, source='fresh D36, adapted RF', macro_f1_expected=0.8260),
    ]
    for p in panels:
        matrix = np.asarray(p['matrix'], dtype=int)
        assert matrix.shape == (4,4) and np.all(matrix >= 0)
        assert int(matrix.sum()) == p['n']
        assert int(np.trace(matrix)) == p['correct']
        tp = np.diag(matrix)
        f1 = 2 * tp / (matrix.sum(axis=0) + matrix.sum(axis=1))
        p['accuracy_percent'] = 100 * p['correct'] / p['n']
        p['macro_f1'] = float(np.mean(f1))
        p['class_support'] = matrix.sum(axis=1).tolist()
        if 'macro_f1_expected' in p:
            assert abs(p['macro_f1'] - p['macro_f1_expected']) < 0.00005
            assert p['class_support'] == [90] * 4
    assert sum(p['n']-p['correct'] for p in panels[3:]) == 88

    data = dict(
        class_order=CLASSES,
        panels=panels,
        provenance=[
            dict(file=str(EXISTING.relative_to(ROOT)), sha256=sha(EXISTING)),
            dict(file=str(FRESH.relative_to(ROOT)), sha256=sha(FRESH)),
        ],
        new_matrix_provenance='Uniquely reconstructed from the supplied report: class supports, recalls, and explicit locations of all 88 errors; macro-F1 and correct counts independently reproduced.',
        display_scope='Xapian restores the previously agreed covered-configuration panel (all 402 scoring inputs in 1800/4/8). Other applications retain exactly the prior figure counts. No observations are selectively removed within a displayed configuration.',
        xapian_cross_configuration_reference=dict(n=2813, correct=2492, physical_runs=84,
            matrix=pooled.tolist(), accuracy_percent=100*2492/2813,
            configurations={name:dict(n=g['n'],correct=g['correct'],accuracy_percent=100*g['correct']/g['n'])
                            for name,g in existing['xapian_configuration48'].items()},
            note='Cross-configuration results remain documented as an applicability boundary. 99.00% must not be described as accuracy across all configurations.'),
        scope='Per-application validation from different experiment batches and configurations; not a common six-application test matrix.',
        uncertainty='Descriptive confusion counts, no inferential test or independent-frame assumption.',
        model_scope='The three adapted RFs are independently validated classification models. This figure does not claim that previous online control or overhead runs used these adapted weights.',
    )
    (OUT/'source_data.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    with (OUT/'source_counts.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['application','true_class','predicted_class','count','true_class_support','row_percent'])
        for p in panels:
            for actual, row in enumerate(p['matrix']):
                for predicted, count in enumerate(row):
                    writer.writerow([p['app'],CLASSES[actual],CLASSES[predicted],count,sum(row),100*count/sum(row)])
    return panels


def draw(panels):
    # Final full-text-width dimensions; six horizontal panels, as in the original.
    # Use at 182 mm width: reducing to a single column makes the labels too small.
    plt.rcParams.update({
        'font.family':'sans-serif', 'font.sans-serif':['DejaVu Sans'], 'font.size':7,
        'pdf.fonttype':42, 'svg.fonttype':'none',
        'axes.linewidth':0.5, 'savefig.dpi':600,
    })
    fig = plt.figure(figsize=(7.16,1.80), facecolor='white')
    grid = fig.add_gridspec(1,6, left=0.055, right=0.992,
                            bottom=0.265, top=0.82, wspace=0.12)
    order = ['Xapian','Img-dnn','Specjbb','Masstree','Moses','Login']
    panels = sorted(panels,key=lambda p:order.index(p['app']))
    short_labels = ['no','cpu','cache','mem']
    for i,p in enumerate(panels):
        ax = fig.add_subplot(grid[0,i])
        ax.set_label(chr(97+i))
        matrix = np.asarray(p['matrix'])
        row_percent = 100*matrix/matrix.sum(axis=1,keepdims=True)
        heat = ax.imshow(row_percent, cmap='Blues', vmin=0, vmax=100, interpolation='nearest')
        ax.set_xticks(range(4), short_labels, fontsize=5.5)
        ax.set_yticks(range(4), short_labels if i==0 else [],
                      rotation=90,ha='center',va='center',rotation_mode='anchor',fontsize=5.5)
        ax.tick_params(length=0, pad=2)
        ax.tick_params(axis='y',pad=5)
        ax.set_xlabel('Predicted',fontsize=7,labelpad=3)
        for spine in ax.spines.values(): spine.set_visible(False)
        for actual,predicted in np.ndindex(4,4):
            ax.text(predicted, actual, str(matrix[actual,predicted]), ha='center', va='center',
                    fontsize=6.2, color='white' if row_percent[actual,predicted] >= 60 else '#18354a')
        ax.set_title(p['app'],fontsize=8.2,pad=5)
    fig.text(0.012,0.54,'Actual',rotation=90,rotation_mode='anchor',ha='center',va='center',fontsize=7)
    fig.text(0.515,0.025,'Xapian: covered configuration (1800 QPS, 4 cores, 8 LLC ways).',
             ha='center',va='bottom',fontsize=5.5,color='#333333')
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig, json_out=OUT/'RF_six_lc_row.alignment.json', strict=True)
    fig.savefig(OUT/'RF_six_lc_row.pdf',metadata={'CreationDate':None,'ModDate':None})
    fig.savefig(OUT/'RF_six_lc_row.svg')
    fig.savefig(OUT/'RF_six_lc_row.png',dpi=600)
    fig.savefig(OUT/'RF_six_lc_row.tiff',dpi=600,pil_kwargs={'compression':'tiff_lzw'})
    plt.close(fig)


if __name__ == '__main__':
    panels = build_data()
    draw(panels)
    print(json.dumps({p['app']:dict(n=p['n'],correct=p['correct'],accuracy_percent=round(p['accuracy_percent'],2)) for p in panels},ensure_ascii=False))
