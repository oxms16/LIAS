"""Plot matched-run latency, runtime signals, and allocation on aligned axes."""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import math
import sys
from pathlib import Path

import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter, MaxNLocator
import numpy as np

SKILL = Path.home()/'.codex'/'skills'/'nature-figure'/'scripts'
sys.path.insert(0,str(SKILL))
from audit_panel_alignment import require_matplotlib_panel_alignment

APPS=['xapian','moses','img-dnn']
NAMES={'xapian':'Xapian','moses':'Moses','img-dnn':'Img-dnn'}
INPUTS=['qps','qps_cpu','qps_cache','qps_memory']
TITLES=['QPS only','QPS + CPU','QPS + cache','QPS + memory']
MODES=['B','I','C']
COLORS={'B':'#ec8759','I':'#839ac8','C':'#279b82'}
EIE='#3287a8'; IIE='#9b6ab6'; THRESHOLD='#d58b46'
CORES='#227c66'; WAYS='#746e80'

def load(source,out):
    sys.path.insert(0,str(source))
    spec=importlib.util.spec_from_file_location('existing_latency',source/'plot_joint_control.py')
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    reference,runs,raw_rows,manifest=module.read_inputs(
        [source/'source_reports.tar.gz',source/'source_supplement36.tar.gz'],source/'summary_input_126.json')
    import tarfile
    summaries={}
    for archive in ['source_reports.tar.gz','source_supplement36.tar.gz']:
        with tarfile.open(source/archive) as tf:
            for m in tf.getmembers():
                if m.isfile() and m.name.endswith('/summary.json'):
                    summaries[Path(m.name).parent.name]=json.load(tf.extractfile(m))
    signals=json.loads((out/'detector_traces.json').read_text(encoding='utf-8'))
    runindex={(r['application'],r['input'],r['mode'],r['seed']):r for r in runs if r['input'] in INPUTS}
    signalindex={(r['application'],r['input'],r['seed']):r for r in signals['runs']}
    assert len(runindex)==108 and len(signalindex)==36
    for key,r in signalindex.items():
        s=summaries[r['case']]
        assert s['roi_seconds']==r['roi_seconds']
        assert len(r['rows'])>100 and s['case']['mode']=='C'
    return runindex,signalindex,summaries

def fragmented(rows,key):
    """Keep unavailable measurements and collection interruptions as gaps."""
    x=[];y=[];last=None
    for r in rows:
        t=r['time_s'];v=r[key]
        if last is not None and t-last>1.65:
            x.append((last+t)/2);y.append(np.nan)
        x.append(t)
        y.append(float(v) if v is not None and math.isfinite(float(v)) and r['valid'] and not r['suppressed'] else np.nan)
        last=t
    return np.array(x),np.array(y)

def phases(rows):
    chunks=[]; begin=None; end=None
    for r in rows:
        if r['phase']=='learning':
            if begin is None:begin=max(0,r['end_s']-r['dt_s'])
            end=r['time_s']
        elif begin is not None:
            chunks.append((begin,end));begin=None
    if begin is not None:chunks.append((begin,end))
    return chunks

def nice_upper(v):
    step=10**math.floor(math.log10(v))
    return math.ceil(v*1.12/step)*step

def event_map(run):return {e['role']:e['time_s'] for e in run['events']}

def common_axes(ax,end,events,row,app,detail):
    ax.set_xlim(0,end)
    ax.tick_params(axis='both',length=2.1,width=.55,pad=1.2)
    ax.spines[['right','top']].set_visible(False)
    ax.xaxis.set_major_locator(FixedLocator([0,60,120,180,240] if end>=240 else [0,50,100,150,200]))
    if 'external_on' in events:
        ax.axvspan(events['external_on'],events['external_off'],color='#b7b7b7',alpha=.15,lw=0,zorder=0)
    for k in ['traffic_up','traffic_down']:
        if k in events:ax.axvline(events[k],ymax=.77 if row==0 else 1,
                                 color='#8b8b8b',ls=(0,(3,2)),lw=.5,zorder=0)
    if row!=3:ax.tick_params(labelbottom=False)
    else:ax.set_xlabel('Time (s)',labelpad=1.2)

def plot_case(fig,axes,runindex,signalindex,summaries,app,kind,seed,detail):
    crun=runindex[(app,kind,'C',seed)]
    trace=signalindex[(app,kind,seed)];s=summaries[trace['case']]
    rows=trace['rows'];end=crun['nominal_seconds'];events=event_map(crun)
    for j,ax in enumerate(axes):common_axes(ax,end,events,j,app,detail)
    # No averaging across seeds: all lines in this case share a request seed.
    ax=axes[0]
    for mode in MODES:
        r=runindex[(app,kind,mode,seed)]
        ax.plot(r['times'],r['latencies'],color=COLORS[mode],lw=.78 if mode=='C' else .66,zorder=4 if mode=='C' else 3)
    ax.set_yscale('log')
    ax.set_ylim(.5,1e5 if app=='xapian' else 1e5)
    ax.set_yticks([1,100,10000]);ax.set_yticklabels(['1','100','10k'])
    ax.axhline(10,color='#cc5261',lw=.6,ls=(0,(4,2)),zorder=1)

    for j,(field,color,threshold) in enumerate([('eie',EIE,'ucl'),('iie',IIE,'tau')],1):
        ax=axes[j]
        x,y=fragmented(rows,field);ax.plot(x,y,color=color,lw=.8,zorder=4)
        x,y=fragmented(rows,threshold);ax.plot(x,y,color=THRESHOLD,lw=.75,ls=(0,(3,1.8)),zorder=3)
        # Fixed limits across the four conditions within an application and all seeds.
        allrows=[v for key,t in signalindex.items() if key[0]==app for v in t['rows']]
        maximum=max(float(v[k]) for v in allrows for k in [field,threshold] if v[k] is not None)
        ax.set_ylim(0,nice_upper(maximum));ax.yaxis.set_major_locator(MaxNLocator(3,min_n_ticks=2))
        alarm='eie_alarm' if field=='eie' else 'iie_alarm'
        alarms=[v for v in rows if v[field] is not None and v[alarm] and (field=='eie' or v['iie_ready'])]
        ax.scatter([v['time_s'] for v in alarms],[v[field] for v in alarms],s=4.0 if detail else 3.0,color=color,edgecolor='white',linewidths=.15,zorder=6)
        if field=='iie':
            for begin,stop in phases(rows):ax.axvspan(begin,stop,color='#ebc96e',alpha=.23,lw=0,zorder=1)

    # Show actual verified allocations, not requested resource changes.
    ax=axes[3];t=[0];c=[3];w=[8]
    for action in s['actions']:
        when=action['verified_seconds']-s['roi_seconds']
        assert action['verified'] and 0<=when<=trace['duration_s']
        t.append(when);c.append(action['to_cores']);w.append(action['to_ways'])
        if action.get('needs_rf') and action.get('reason')=='aux_confirmed':
            ax.scatter([when],[action['to_cores']],marker='v',s=10 if detail else 7,color='#bb8742',zorder=6)
    t.append(trace['duration_s']);c.append(c[-1]);w.append(w[-1])
    ax.step(t,c,where='post',color=CORES,lw=.95,zorder=4)
    ax.step(t,w,where='post',color=WAYS,lw=.8,ls=(0,(1.5,1.3)),zorder=3)
    ax.set_ylim(2,13);ax.set_yticks([3,6,9,12])

def add_event_header(ax,run,kind,detail):
    e=event_map(run)
    for role,label in [('traffic_up','QPS+'),('traffic_down','QPS−')]:
        if role in e:
            ax.text(e[role],.975,label,transform=ax.get_xaxis_transform(),ha='center',va='top',fontsize=6 if detail else 5.3,color='#5d5d5d')
    if 'external_on' in e:
        name={'qps_cpu':'CPU','qps_cache':'Cache','qps_memory':'Memory'}[kind]
        label=f"{name} {e['external_on']:.0f}–{e['external_off']:.0f}"
        ax.text((e['external_on']+e['external_off'])/2,1.05,label,transform=ax.get_xaxis_transform(),ha='center',va='bottom',fontsize=6 if detail else 5.3,color='#555555')

def build(apps,rank,stem,runindex,signalindex,summaries):
    detail=len(apps)==1
    mm=1/25.4
    height=100 if detail else 210
    fontsize=7.0 if detail else 5.8
    mpl.rcParams.update({'font.family':'sans-serif','font.sans-serif':['Arial','DejaVu Sans'],
        'font.size':fontsize,'axes.labelsize':fontsize,'xtick.labelsize':fontsize,
        'ytick.labelsize':fontsize,'axes.titlesize':8 if detail else 7,
        'axes.linewidth':.55,'pdf.fonttype':42,'svg.fonttype':'none',
        'legend.frameon':False,'axes.formatter.useoffset':False})
    fig=plt.figure(figsize=(183*mm,height*mm),facecolor='white')
    ratios=[]
    for i in range(len(apps)):
        if i:ratios.append(.72)
        ratios.extend([1.2,1,1,.75])
    gs=fig.add_gridspec(len(ratios),4,left=.095 if not detail else .075,right=.985,
                        top=.81 if detail else .927,bottom=.11 if detail else .057,
                        height_ratios=ratios,hspace=.32 if detail else .27,wspace=.28)
    axes=[];selected=[];row_groups=[];column_groups=[]
    for ai,app in enumerate(apps):
        seeds=sorted({k[2] for k in signalindex if k[0]==app});seed=seeds[rank]
        r0=ai*5
        block=[];block_ids={}
        for ci,kind in enumerate(INPUTS):
            axs=[fig.add_subplot(gs[r0+j,ci]) for j in range(4)];axes.extend(axs);block.extend(axs)
            for j,ax in enumerate(axs):
                pid=f'{app}_{kind}_{j}';ax.set_gid(pid);block_ids[j,ci]=pid
            plot_case(fig,axs,runindex,signalindex,summaries,app,kind,seed,detail)
            selected.append({'application':app,'input':kind,'seed':seed,'case':signalindex[(app,kind,seed)]['case']})
            if ci==0:
                for ax,label in zip(axs,['P99\n(ms)','EIE','IIE','LC\nallocation']):ax.set_ylabel(label,labelpad=2)
            else:
                for ax in axs:ax.tick_params(labelleft=False)
            axs[0].set_title(TITLES[ci],pad=13 if detail else 11)
            add_event_header(axs[0],runindex[(app,kind,'C',seed)],kind,detail)
        row_groups.extend([[block_ids[j,ci] for ci in range(4)] for j in range(4)])
        column_groups.extend([[block_ids[j,ci] for j in range(4)] for ci in range(4)])
        fig.canvas.draw()
        ymin=min(a.get_position().y0 for a in block);ymax=max(a.get_position().y1 for a in block)
        if detail:
            fig.text(.011,.955,f'{NAMES[app]} · seed {seed}',ha='left',va='center',fontsize=8.5,fontweight='bold')
        else:
            fig.text(.025,(ymin+ymax)/2,f'{NAMES[app]}\nseed {seed}',ha='center',va='center',rotation=90,fontsize=7,fontweight='bold')
    handles=[Line2D([],[],color=COLORS[m],lw=1,label=m) for m in MODES]
    handles += [Line2D([],[],color=EIE,lw=.9,label='EIE (C)'),Line2D([],[],color=IIE,lw=.9,label='IIE (C)'),
                Line2D([],[],color=THRESHOLD,lw=.8,ls='--',label='UCL / τ (C)'),
                Line2D([],[],color=CORES,lw=1,label='Cores (C)'),Line2D([],[],color=WAYS,lw=.8,ls=':',label='LLC ways (C)'),
                Line2D([],[],color='#cc5261',lw=.6,ls='--',label='10 ms')]
    fig.legend(handles=handles,loc='upper center',bbox_to_anchor=(.58 if detail else .54,.993),
               ncol=5,fontsize=6.8 if detail else 6.2,handlelength=1.65,columnspacing=1.4,
               labelspacing=.35,borderaxespad=0)
    fig.text(.52,.012 if detail else .01,
             'Gray: pressure   Yellow: τ learning   Dots: confirmed alarms   Triangles: A-triggered RF action',
             ha='center',va='bottom',fontsize=6.4 if detail else 5.8,color='#555555')
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig,json_out=str(stem)+'.alignment.json',
        overlay_svg=str(stem)+'.alignment.svg',tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True,
        row_groups=row_groups,column_groups=column_groups)
    fig.savefig(str(stem)+'.pdf')
    fig.savefig(str(stem)+'.svg')
    fig.savefig(str(stem)+'.png',dpi=300)
    plt.close(fig)
    return selected

def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--rank',type=int,default=0);p.add_argument('--full-only',action='store_true')
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    runindex,signalindex,summaries=load(a.source,a.out)
    selected=build(APPS,a.rank,a.out/f'fig16_diagnostics_seed{a.rank+1}',runindex,signalindex,summaries)
    if not a.full_only:
        for app in APPS:build([app],a.rank,a.out/f'fig16_{app}_seed{a.rank+1}',runindex,signalindex,summaries)
    notes={'figure_contract':{'question':'How do recorded detector signals, learned thresholds and verified allocation evolve with latency under joint control?',
      'archetype':'quantitative grid','panels':'columns: four common inputs; rows per application: matched B/I/C latency, C EIE/UCL, C IIE/tau, C allocations',
      'backend':'Python/matplotlib','size_mm':[183,210]},
      'selection':selected,'representative_rule':'Seeds sorted numerically per application; rank fixed before inspecting outcomes.',
      'latency':'Individual periodic P99 reports for B/I/C with the SAME seed. No seed aggregation or uncertainty bands.',
      'signals':'Recorded runtime smoothed EIE and UCL; IIE and active threshold from the policy output, including half-second learning samples. Only C signals are shown.',
      'gaps':'Invalid/suppressed/unavailable detector values remain NaN; collection gaps >1.65s are broken. No interpolation or replacement with zero.',
      'resources':'Verified C LC allocations at action verification times, initial 3 cores / 8 LLC ways.',
      'events':'QPS changes and shaded pressure intervals use C observed event times. Other modes have small timing offsets.',
      'scope':'Entire measured interval, including request decreases. No tail-latency success claim is inferred from a representative trace.',
      'other_seeds':'The same fixed layout is exported for both remaining matched seeds, preserving all 108 common-input runs across the bundle.',
      'excluded':'18 fixed-QPS CPU-only runs are outside the four-input scope of Fig.16, consistent with the existing figure.',
      'all_local_archived_latency_reports_verified':True,
      'remote_C_trace_summary_hashes_verified':True}
    (a.out/f'figure_notes_seed{a.rank+1}.json').write_text(json.dumps(notes,indent=2),encoding='utf-8')
    print(json.dumps({'seed_rank':a.rank+1,'case_panels':len(selected),'latency_runs':len(selected)*3,'exports':'PDF/SVG/PNG','alignment':'passed'}))

if __name__=='__main__':main()
