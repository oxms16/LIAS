"""C-section traces from all 15 formal runs; no normalization or seed selection.

Contract: IIE responds to load growth; CPI responses differ by application;
periodic request P99 reveals saturation and queueing. Main figure compares the
predeclared 0--240 s load schedule. Five companion pages retain every measured
post-start sample through LC exit, including the queue-draining stage.
Quantitative grid; Python only; existing Figure 11 style inherited, not data logic.
"""
import csv
import gzip
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.ticker import FuncFormatter, LogLocator, MaxNLocator, NullLocator
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / 'figures'
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(Path.home() / '.codex/skills/nature-figure/scripts'))
from audit_panel_alignment import require_matplotlib_panel_alignment

with gzip.open(HERE/'BC_evidence.json.gz', 'rt', encoding='utf-8') as source:
    bundle = json.load(source)
runs = [e['files'] for e in bundle['runs'] if e['files']['case.json']['stage']=='C']
assert len(runs)==15
apps = ['xapian','moses','img-dnn','specjbb','masstree']
display = dict(zip(apps, ['Xapian','Moses','Img-dnn','Specjbb','Masstree']))
seeds = [6501,6503,6505]
colors = {'IIE':'#66bda4','CPI':'#ed9275','P99':'#8a9ec8'}
rows = []
taus = {}
ends = {}
for f in runs:
    c,spec,s=f['case.json'],f['effective_protocol.json'],f['summary.json']
    app,seed=c['application'],c['seed']
    assert seed in seeds and app in apps and not s['actions'] and s['RF_calls']==0
    assert s['status']=='passed' and f['audit.json']['passed']
    origin=s['ROI_seconds']
    exit_time=s['LC_exit_seconds']-origin
    taus[app]=spec['tau0']
    ends[(app,seed)]=exit_time
    for frame in f['frames.jsonl']:
        t=frame['end_seconds']-origin
        if not 0 <= t <= exit_time or not frame['valid']:
            continue
        rates=frame.get('rates') or {}
        sig=frame.get('signals',{})
        if sig.get('iie') is not None:
            rows.append(dict(application=app,seed=seed,time_s=t,metric='IIE',value=sig['iie']))
        if rates.get('instructions',0)>0:
            rows.append(dict(application=app,seed=seed,time_s=t,metric='CPI',value=rates['cpu-cycles']/rates['instructions']))
    for report in f['reports.json']:
        t=report['observed_seconds']-origin
        if 0<=t<=exit_time and report['completed_since_last_report']>0:
            assert report['p99_ms']>0
            rows.append(dict(application=app,seed=seed,time_s=t,metric='P99',value=report['p99_ms']))
raw=pd.DataFrame(rows)
assert set(zip(raw.application,raw.seed))=={(a,s) for a in apps for s in seeds}
raw.to_csv(OUT/'C_full_trace_source.csv',index=False)
main=raw[raw.time_s<240].copy()
main['bin']=np.floor(main.time_s).astype(int)
# Each run contributes at most one value per 1-second bin before seed aggregation.
per_seed=main.groupby(['application','seed','metric','bin'],as_index=False).value.median()
agg=per_seed.groupby(['application','metric','bin']).value.agg(['median','min','max','count']).reset_index()
agg.to_csv(OUT/'C_1s_three_seed_summary.csv',index=False)

plt.rcParams.update({
    'font.family':'sans-serif','font.sans-serif':['Arial','DejaVu Sans'],
    'font.size':7,'axes.labelsize':7,'axes.titlesize':8.5,
    'xtick.labelsize':6,'ytick.labelsize':6,'axes.linewidth':.65,
    'pdf.fonttype':42,'svg.fonttype':'none','legend.frameon':False,
})


def format_axis(ax, metric, limit):
    ax.set_xlim(0,limit)
    for x in [60,120,180]:
        ax.axvline(x,color='#8d8d8d',linestyle='--',linewidth=.6,zorder=0)
    ax.axvspan(0,60,color='#e9e9e9',alpha=.45,zorder=-1)
    if limit>242:
        ax.axvline(240,color='#8d8d8d',linestyle=':',linewidth=.6,zorder=0)
        ax.axvspan(240,limit,color='#eeeeee',alpha=.65,zorder=-1)
    ax.tick_params(length=2.5,width=.65,pad=1.8)
    for spine in ax.spines.values():
        spine.set_visible(True)
    if metric=='P99':
        ax.set_yscale('log')
        ax.yaxis.set_major_locator(LogLocator(base=10,numticks=4))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda x,pos:f'{x:g}'))
        ax.yaxis.set_minor_locator(NullLocator())
    else:
        ax.yaxis.set_major_locator(MaxNLocator(nbins=3,min_n_ticks=2))


def save_alignment(fig, stem):
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig,json_out=OUT/f'{stem}.alignment.json',
                                       overlay_svg=OUT/f'{stem}.alignment.svg',
                                       tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True)


fig,axes=plt.subplots(3,5,figsize=(7.2,3.5),sharex=True)
fig.subplots_adjust(left=.085,right=.985,bottom=.17,top=.84,wspace=.55,hspace=.30)
for col,app in enumerate(apps):
    for row,metric in enumerate(['IIE','CPI','P99']):
        ax=axes[row,col]
        gg=agg[(agg.application==app)&(agg.metric==metric)].set_index('bin').reindex(range(240))
        x=np.arange(240)+.5
        ax.fill_between(x,gg['min'].to_numpy(float),gg['max'].to_numpy(float),
                        color=colors[metric],alpha=.23,linewidth=0)
        ax.plot(x,gg['median'].to_numpy(float),color=colors[metric],linewidth=.8)
        format_axis(ax,metric,240)
        ax.set_xticks([0,60,120,180,240])
        if row==0:
            ax.axhline(taus[app],color='#e56770',linestyle='--',linewidth=.7)
            ax.set_ylim(bottom=0)
            ax.set_title(display[app],pad=20)
            for xx,label in [(30,'Ref.'),(90,'20%'),(150,'60%'),(210,'100%')]:
                ax.text(xx,1.045,label,transform=ax.get_xaxis_transform(),ha='center',va='bottom',fontsize=5.7)
        if row==2:
            ax.set_xlabel('Time (s)',labelpad=3)
        if col==0:
            ax.set_ylabel({'IIE':'IIE','CPI':'CPI','P99':'Periodic P99 (ms)'}[metric],labelpad=5)
fig.text(.535,.027,'Lines: median; shading: min–max across 3 seeds in 1 s bins. Red dashed: independent τ. P99 uses a log scale.',
         ha='center',va='bottom',fontsize=6)
save_alignment(fig,'C_IIE_CPI_latency')
fig.savefig(OUT/'C_IIE_CPI_latency.pdf')
fig.savefig(OUT/'C_IIE_CPI_latency.svg')
fig.savefig(OUT/'C_IIE_CPI_latency.png',dpi=600)
fig.savefig(OUT/'C_IIE_CPI_latency.tiff',dpi=600,pil_kwargs={'compression':'tiff_lzw'})
plt.close(fig)

# Complete time series for all seeds, including post-240-s draining.
with PdfPages(OUT/'C_all15_complete_traces.pdf') as pdf:
    for app in apps:
        fig,axes=plt.subplots(3,3,figsize=(7.2,4.8),sharex=True)
        fig.subplots_adjust(left=.10,right=.98,bottom=.16,top=.85,wspace=.35,hspace=.30)
        limit=math.ceil(max(ends[(app,s)] for s in seeds)/60)*60
        for col,seed in enumerate(seeds):
            for row,metric in enumerate(['IIE','CPI','P99']):
                ax=axes[row,col]
                rr=raw[(raw.application==app)&(raw.seed==seed)&(raw.metric==metric)]
                ax.plot(rr.time_s,rr.value,color=colors[metric],linewidth=.75)
                format_axis(ax,metric,limit)
                ax.set_xticks(np.arange(0,limit+1,60))
                if row==0:
                    ax.axhline(taus[app],color='#e56770',linestyle='--',linewidth=.7)
                    ax.set_ylim(bottom=0)
                    ax.set_title(f'{display[app]} — seed {seed}',pad=8)
                if row==2:
                    ax.set_xlabel('Time (s)',labelpad=3)
                if col==0:
                    ax.set_ylabel({'IIE':'IIE','CPI':'CPI','P99':'Periodic P99 (ms)'}[metric],labelpad=5)
        fig.text(.52,.04,'Gray: reference stage (0–60 s) and post-240 s draining. Dashed verticals: scheduled load-stage boundaries.',ha='center',fontsize=6.5)
        fig.text(.52,.012,'All post-start valid counter samples and nonempty latency reports through LC exit; no seed selection or min–max scaling.',ha='center',fontsize=6.5)
        save_alignment(fig,f'C_complete_{app}')
        pdf.savefig(fig)
        fig.savefig(OUT/f'C_complete_{app}.png',dpi=300)
        plt.close(fig)

notes={
    'question':'Do IIE trajectories reveal rising intrinsic load, compared with CPI and observed latency?',
    'backend':'Python / matplotlib','reuse':'Original Figure 11 visual style only; actual relative-deviation IIE and independently calibrated tau.',
    'runs':15,'applications':apps,'seeds':seeds,
    'main':'All 15 runs; 0–240 s predeclared reference/evaluation schedule; 1-second within-run medians, then seed median and observed min–max. No interpolation.',
    'complete_companion':'Five pages, three seeds each; every valid post-start sample until LC exit, including draining. Warm-up precedes time zero.',
    'IIE_first_missing':'Reference acquisition has no defined IIE; these samples are not filled with zeros.',
    'P99':'Observed periodic P99, not all-request or pooled-stage P99. Log axis; reports without completed requests not plotted as zero latency.',
    'row_units':'Actual unnormalized IIE; raw cycles/instruction CPI; latency in milliseconds.',
    'counts':{'full_source_rows':len(raw),'main_source_rows':len(main),'main_aggregate_bins':len(agg)},
    'tau':taus,'LC_exit_s':{f'{a}/{s}':v for (a,s),v in ends.items()},
    'exclusions':'No application, seed or completed run excluded. Main panel has a fixed scientific time window; all remaining measurements retained in the companion.'
}
(OUT/'C_figure_notes.json').write_text(json.dumps(notes,indent=2,ensure_ascii=False),encoding='utf-8')
print(json.dumps({'runs':len(runs),'source_rows':len(raw),'main_plot':'C_IIE_CPI_latency.pdf','complete_pages':5}))
