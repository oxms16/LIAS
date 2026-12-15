"""Portable baseline plots from exact published tables; paper layouts are separate."""
from collections import defaultdict
from pathlib import Path
import csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'data/baseline_comparison_six_lc_20261215'
OUT=ROOT/'reproduced/update_20261215'
APPS=['Xapian','Img-dnn','SPECjbb','Masstree','Moses','Login']
METHODS=['Lias','PARTIES','CLITE','OSML+','Orchid']
COLORS=['#69b4a2','#e99a87','#8b9dcb','#dd83b2','#afb553']

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with (BASE/'latency_periods.csv').open(newline='',encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    groups=defaultdict(list)
    for r in rows:groups[r['application'],r['method']].append(r)
    fig,axes=plt.subplots(3,2,figsize=(10,9),layout='constrained')
    for ax,app in zip(axes.flat,APPS):
        for method,color in zip(METHODS,COLORS):
            rs=sorted(groups[app,method],key=lambda r:float(r['measured_seconds']))
            ax.plot([float(r['measured_seconds']) for r in rs],[float(r['p99_over_qos']) for r in rs],label=method,color=color,lw=1)
        ax.axhline(1,color='red',ls='--',lw=.8);ax.set_yscale('log');ax.set_title(app);ax.set_xlabel('Time (s)');ax.set_ylabel('P99 / QoS')
    axes.flat[0].legend(fontsize=8,ncol=3)
    fig.savefig(OUT/'baseline_latency_six_lc.pdf');plt.close(fig)
    with (BASE/'qos_be_metrics.csv').open(newline='',encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
    table={(r['application'],r['method']):r for r in rows}
    fig,axes=plt.subplots(2,1,figsize=(10,6),layout='constrained',sharex=True)
    x=np.arange(len(APPS));width=.15
    for i,(method,color) in enumerate(zip(METHODS,COLORS)):
        pos=x+(i-2)*width
        for ax,key in zip(axes,['periodic_qos_violation_pct','compliant_be_gips']):
            ax.bar(pos,[float(table[app,method][key]) for app in APPS],width=width,label=method,color=color)
    axes[0].set_ylabel('Periodic QoS violations (%)');axes[0].legend(ncol=5,fontsize=8)
    axes[1].set_ylabel('QoS-gated BE instruction\nthroughput (GIPS)');axes[1].set_xticks(x,APPS)
    fig.savefig(OUT/'baseline_qos_be_instruction_throughput_six_lc.pdf');plt.close(fig)
    print(OUT)

if __name__=='__main__':main()
