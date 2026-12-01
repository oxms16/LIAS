"""Keep the three-seed latency comparison and add a small signal-example strip."""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import sys
from pathlib import Path

import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import MaxNLocator
import numpy as np

sys.path.insert(0,str(Path.home()/'.codex'/'skills'/'nature-figure'/'scripts'))
from audit_panel_alignment import require_matplotlib_panel_alignment

APPS=['xapian','moses','img-dnn']
NAMES={'xapian':'Xapian','moses':'Moses','img-dnn':'Img-dnn'}
INPUTS=['qps','qps_cpu','qps_cache','qps_memory']
TITLES=['QPS only','QPS + CPU','QPS + cache','QPS + memory']
# Cover both CPU and LLC additions, including an application with timing limits.
# Seeds are selected by numeric order, never by the size of their benefit.
EXAMPLES=[('xapian','qps_memory'),('moses','qps_cache'),('img-dnn','qps_cpu')]

def imported(path,name):
    sys.path.insert(0,str(path.parent))
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def write_csv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--diagnostics',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    old=imported(a.source/'plot_joint_control.py','aggregate_latency')
    diag=imported(a.diagnostics/'plot_fig16_diagnostics.py','diagnostic_helpers')
    reference,runs,raw,manifest=old.read_inputs([a.source/'source_reports.tar.gz',a.source/'source_supplement36.tar.gz'],a.source/'summary_input_126.json')
    ri,si,summaries=diag.load(a.source,a.diagnostics)
    assert len(ri)==108 and len(si)==36
    values=np.concatenate([r['latencies'] for r in runs])
    assert np.all(np.isfinite(values)) and np.all(values>0),'Log latency requires finite positive observations.'

    mpl.rcParams.update({'font.family':'sans-serif','font.sans-serif':['Arial','DejaVu Sans'],
        'font.size':6.0,'axes.labelsize':6.2,'axes.titlesize':6.8,'xtick.labelsize':5.5,
        'ytick.labelsize':5.5,'axes.linewidth':.55,'pdf.fonttype':42,'svg.fonttype':'none',
        'axes.spines.top':False,'axes.spines.right':False,'savefig.facecolor':'white'})
    # Physical dimensions: 183 by 126 mm, with editable vector exports.
    fig=plt.figure(figsize=(7.204724409,4.960629921))
    fig.text(.02,.982,'(a) Latency: three-seed median and range',ha='left',va='top',fontsize=7,fontweight='bold')
    lh=[Line2D([],[],color=old.COLORS[m],marker=old.MARKERS[m],lw=.8,ms=2.1,label=m) for m in old.MODES]
    lh.append(Line2D([],[],color='#e05a63',lw=.65,ls='--',label='10 ms'))
    fig.legend(handles=lh,loc='upper center',bbox_to_anchor=(.73,.987),ncol=4,
               fontsize=6.4,handlelength=1.7,columnspacing=1.2,frameon=False,borderaxespad=0)
    gs=fig.add_gridspec(3,4,left=.092,right=.987,top=.887,bottom=.506,wspace=.24,hspace=.33)
    plot_rows=[];allaxes=[];row_groups=[];column_groups=[];overview_ids={}
    for ai,app in enumerate(APPS):
        rr=[r for r in runs if r['application']==app and r['input'] in INPUTS]
        pos=np.concatenate([r['latencies'] for r in rr]); lower=10**math.floor(math.log10(float(pos.min())))
        data_upper=10**math.ceil(math.log10(float(pos.max())))
        upper=10**(math.log10(lower)+(math.log10(data_upper)-math.log10(lower))/.78)
        end=int(math.ceil(max(r['roi_end_s'] for r in rr)/10)*10)
        for ci,(kind,title) in enumerate(zip(INPUTS,TITLES)):
            ax=fig.add_subplot(gs[ai,ci]);pid=f'lat_{app}_{kind}';ax.set_gid(pid)
            allaxes.append(ax);overview_ids[ai,ci]=pid
            selected=[r for r in rr if r['input']==kind]
            old.draw_panel(ax,selected,(lower,upper),end,plot_rows,app,kind)
            if ai==0:ax.set_title(title,pad=4)
            if ci==0:ax.set_ylabel(NAMES[app]+'\nP99 (ms)',labelpad=2)
            else:ax.tick_params(labelleft=False)
            if ai==2:ax.set_xlabel('Time (s)',labelpad=1)
    row_groups += [[overview_ids[r,c] for c in range(4)] for r in range(3)]
    column_groups += [[overview_ids[r,c] for r in range(3)] for c in range(4)]

    fig.text(.02,.416,'(b) C: recorded signal examples',ha='left',va='top',fontsize=7,fontweight='bold')
    sh=[Line2D([],[],color=diag.EIE,lw=.8,label='EIE'),Line2D([],[],color=diag.IIE,lw=.8,label='IIE'),
        Line2D([],[],color=diag.THRESHOLD,lw=.8,ls='--',label='UCL / τ'),
        Line2D([],[],color=diag.CORES,marker='v',ls='None',ms=3,label='CPU +'),
        Line2D([],[],color=diag.WAYS,marker='D',ls='None',ms=2.8,label='LLC +')]
    fig.legend(handles=sh,loc='upper center',bbox_to_anchor=(.68,.424),ncol=5,
               fontsize=6,handlelength=1.45,columnspacing=1.0,frameon=False,borderaxespad=0)
    lowergs=fig.add_gridspec(2,3,left=.092,right=.987,top=.315,bottom=.078,wspace=.24,hspace=.31)
    example_ids={};selection=[];export_signals=[];export_actions=[]
    for ci,(app,kind) in enumerate(EXAMPLES):
        seed=min(k[2] for k in si if k[0]==app and k[1]==kind)
        trace=si[(app,kind,seed)];run=ri[(app,kind,'C',seed)];s=summaries[trace['case']]
        rows=trace['rows'];events=diag.event_map(run);duration=run['nominal_seconds']
        selection.append(dict(application=app,input=kind,seed=seed,case=trace['case']))
        export_signals.extend(dict(case=trace['case'],**row) for row in rows)
        for j,(field,threshold,color) in enumerate([('eie','ucl',diag.EIE),('iie','tau',diag.IIE)]):
            ax=fig.add_subplot(lowergs[j,ci]);pid=f'example_{app}_{field}';ax.set_gid(pid)
            allaxes.append(ax);example_ids[j,ci]=pid
            ax.set_xlim(0,duration)
            if 'external_on' in events:ax.axvspan(events['external_on'],events['external_off'],color='#b7b7b7',alpha=.16,lw=0,zorder=0)
            for role in ['traffic_up','traffic_down']:
                ax.axvline(events[role],color='#999999',ls=(0,(3,2)),lw=.45,zorder=0)
            x,y=diag.fragmented(rows,field);ax.plot(x,y,color=color,lw=.8,zorder=4)
            x,y=diag.fragmented(rows,threshold);ax.plot(x,y,color=diag.THRESHOLD,lw=.75,ls=(0,(3,1.8)),zorder=3)
            maximum=max(float(row[k]) for row in rows for k in [field,threshold] if row[k] is not None)
            ax.set_ylim(0,maximum*(1.40 if j==1 else 1.12));ax.yaxis.set_major_locator(MaxNLocator(3,min_n_ticks=2))
            ax.set_xticks([0,60,120,180,240] if duration>=240 else [0,50,100,150,200])
            ax.tick_params(length=2,width=.55,pad=1.1)
            if ci==0:ax.set_ylabel(field.upper(),labelpad=2)
            if j==0:
                ax.tick_params(labelbottom=False)
                title=NAMES[app]+' · '+TITLES[INPUTS.index(kind)]+'\nC, seed '+str(seed)
                ax.set_title(title,pad=4,fontsize=6.5,linespacing=1.15)
            else:
                ax.set_xlabel('Time (s)',labelpad=1)
                for start,stop in diag.phases(rows):ax.axvspan(start,stop,color='#ebc96e',alpha=.25,lw=0,zorder=1)
                for action in s['actions']:
                    assert action['verified']
                    when=action['verified_seconds']-s['roi_seconds']
                    dc=action['to_cores']-action['from_cores'];dw=action['to_ways']-action['from_ways']
                    if dc:ax.scatter([when],[.93],marker='v',s=12,color=diag.CORES,transform=ax.get_xaxis_transform(),zorder=7)
                    if dw:ax.scatter([when],[.83],marker='D',s=10,color=diag.WAYS,transform=ax.get_xaxis_transform(),zorder=7)
                    export_actions.append(dict(case=trace['case'],time_s=when,cpu_delta=dc,LLC_delta=dw,
                        verified_cores=action['to_cores'],verified_LLC_ways=action['to_ways'],trigger=action['reason']))
    row_groups += [[example_ids[r,c] for c in range(3)] for r in range(2)]
    column_groups += [[example_ids[r,c] for r in range(2)] for c in range(3)]
    fig.text(.54,.006,'Gray: resource pressure   Yellow: τ learning   Resource markers: verified C additions',
             ha='center',va='bottom',fontsize=5.6,color='#555555')
    stem=a.out/'fig16_compact'
    fig.canvas.draw()
    require_matplotlib_panel_alignment(fig,axes=allaxes,row_groups=row_groups,column_groups=column_groups,
        json_out=str(stem)+'.alignment.json',overlay_svg=str(stem)+'.alignment.svg',
        tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True)
    fig.savefig(str(stem)+'.pdf');fig.savefig(str(stem)+'.svg');fig.savefig(str(stem)+'.png',dpi=300)
    plt.close(fig)
    write_csv(a.out/'source_aggregate_latency.csv',plot_rows)
    write_csv(a.out/'source_signal_examples.csv',export_signals)
    write_csv(a.out/'source_resource_events.csv',export_actions)
    notes={'figure_contract':{'question':'What is the three-seed latency response across all common inputs, and what do recorded C signals look like in a few resource-control examples?',
        'archetype':'quantitative grid','backend':'Python/matplotlib','size_mm':[183,126]},
        'overview':{'runs':108,'applications':3,'inputs':4,'modes':['B','I','C'],'seeds_per_condition':3,
          'statistic':'Median within each run in one-second bins, then median and min/max across all three seeds; bins missing any seed remain gaps.',
          'scope':'Complete measurement intervals, including request decreases.'},
        'examples':selection,'example_rule':'One example per application; memory, cache and CPU inputs provide LLC/CPU response coverage. The lowest-numbered seed is fixed in each case.',
        'signals':'Actual C runtime outputs, not pointwise seed aggregates. No re-estimation of UCL/tau, smoothing, interpolation or zero fill.',
        'events':'Markers denote each verified CPU/LLC addition. They do not imply that the original EIE alone triggered the action; auxiliary A/RF can trigger actions.',
        'interpretation':'Illustrations are not additional aggregate evidence. Overall comparisons use all 108 runs in panel (a).',
        'untouched':'Original manuscript and prior figures remain unchanged.',
        'reduction':'18 panels instead of 48; 126mm high instead of 210mm at the same 183mm width.'}
    (a.out/'figure_notes.json').write_text(json.dumps(notes,indent=2),encoding='utf-8')
    print(json.dumps({'overview_runs':108,'signal_examples':3,'panels':18,'height_mm':126,'alignment':'passed'}))

if __name__=='__main__':main()
