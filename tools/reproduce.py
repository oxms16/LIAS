"""Offline plots from measured source data. Does not launch hardware workloads.

These are portable data-reproduction plots, not pixel-identical manuscript layouts.
"""
import csv,json,sys
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'reproduced'

def rows(path):
    with (ROOT/path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def main():
    OUT.mkdir(exist_ok=True)
    data=json.loads((ROOT/'output/D_RF_sixLC_row_20261128/source_data.json').read_text(encoding='utf-8-sig'))
    fig,axes=plt.subplots(1,6,figsize=(17,3.2))
    rf=[]
    for ax,p in zip(axes,data['panels']):
        matrix=np.asarray(p['matrix'],dtype=int)
        assert matrix.shape==(4,4) and (matrix>=0).all()
        ax.imshow(matrix/matrix.sum(axis=1,keepdims=True),vmin=0,vmax=1,cmap='Blues')
        for i in range(4):
            for j in range(4):ax.text(j,i,str(matrix[i,j]),ha='center',va='center',fontsize=8)
        ax.set(xticks=range(4),yticks=range(4),xticklabels=['None','CPU','Cache','Memory'],yticklabels=['None','CPU','Cache','Memory'])
        ax.tick_params(axis='x',labelrotation=50)
        accuracy=float(np.trace(matrix)/matrix.sum());ax.set_title(f"{p['app']}\n{accuracy:.2%}")
        rf.append({'application':p['app'],'n':int(matrix.sum()),'correct':int(np.trace(matrix)),'accuracy':accuracy})
    fig.tight_layout();fig.savefig(OUT/'rf_confusion.pdf');plt.close(fig)

    grouped=defaultdict(list)
    for r in rows('output/figures/fig16_compact_20261128/source_aggregate_latency.csv'):
        grouped[r['application'],r['input'],r['mode']].append(r)
    apps=['xapian','moses','img-dnn'];inputs=['qps','qps_cpu','qps_cache','qps_memory']
    fig,axes=plt.subplots(3,4,figsize=(14,9),squeeze=False)
    for i,app in enumerate(apps):
        for j,kind in enumerate(inputs):
            ax=axes[i,j]
            for mode in ['B','I','C']:
                rr=grouped[app,kind,mode]
                x=[float(r['bin_center_s']) for r in rr]
                y=[float(r['median_periodic_p99_ms']) if r['median_periodic_p99_ms'] else np.nan for r in rr]
                ax.plot(x,y,label=mode,lw=1)
            ax.set(title=app+' / '+kind,xlabel='Time (s)',ylabel='Periodic P99 (ms)');ax.legend()
    fig.tight_layout();fig.savefig(OUT/'joint_control.pdf');plt.close(fig)

    overhead=rows('output/F_overhead_revision_20261125/F54_group_metrics.csv')
    fig,ax=plt.subplots(figsize=(8,4))
    full=[r for r in overhead if r['variant']=='full']
    ax.bar([r['application'] for r in full],[float(r['median_P99_delta_ms']) for r in full])
    ax.set(ylabel='Median paired P99 increase (ms)',title='Full monitoring versus no monitoring (3 paired runs per app)')
    fig.tight_layout();fig.savefig(OUT/'monitoring_overhead.pdf');plt.close(fig)

    means=rows('data/baselines/scenario_method_means.csv')
    fig,axes=plt.subplots(1,3,figsize=(14,4))
    for ax,scenario in zip(axes,['qps_only','external_only','qps_external']):
        rr=[r for r in means if r['scenario']==scenario]
        ax.bar([r['method'] for r in rr],[100*float(r['mean_QoS_violation_ratio']) for r in rr])
        ax.set(title=scenario,ylabel='Mean periodic QoS violation (%)');ax.tick_params(axis='x',labelrotation=40)
    fig.tight_layout();fig.savefig(OUT/'baseline_qos.pdf');plt.close(fig)
    result={'rf':rf,'joint_control_series':len(grouped),'overhead_groups':len(overhead),
            'baseline_groups':len(means),'source':'Measured source tables; no synthetic measurements',
            'plot_scope':'Portable derived plots; manuscript PDFs are in paper_figures'}
    (OUT/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
