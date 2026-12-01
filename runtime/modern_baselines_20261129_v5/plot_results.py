"""Produce figures13/14/15 from accepted run artifacts; never executes workloads."""
import argparse,json
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

SCENARIOS=['qps_only','external_only','qps_external']
METHODS=['Lias','PARTIES','CLITE','OSML+','Orchid']
APPS=['xapian','moses','img-dnn']
def read(p):return json.loads(p.read_text())
def render(rows,out,synthetic=False):
    out.mkdir(parents=True,exist_ok=True)
    colors=dict(zip(METHODS,plt.cm.tab10.colors))
    fig,axes=plt.subplots(3,3,figsize=(13,9),squeeze=False)
    for i,app in enumerate(APPS):
        for j,scenario in enumerate(SCENARIOS):
            ax=axes[i,j]
            for row in rows:
                c=row['case']
                if (c['application'],c['scenario'])!=(app,scenario):continue
                periods=row['metrics']['periods'];origin=row['summary']['measurement_origin_seconds']
                ax.plot([p['end_seconds']-origin for p in periods],[p['p99_ms']/c['qos_ms'] for p in periods],label=c['method'],color=colors[c['method']])
                for event in row.get('events',[]):
                    if event['kind'] in ('pressure_start','pressure_stop','qps'):
                        t=event['observed_seconds']-origin
                        ax.axvline(t,color=colors[c['method']],alpha=.15,linewidth=.5)
            ax.axhline(1,color='red',linestyle='--',linewidth=.8)
            ax.set(title=app+' / '+scenario,xlabel='Measurement time (s)',ylabel='Period P99 / QoS')
            ax.set_yscale('log');ax.grid(alpha=.2)
    handles,labels=axes[0,0].get_legend_handles_labels()
    fig.legend(handles,labels,loc='upper center',ncol=5);fig.tight_layout(rect=(0,0,1,.96))
    savefig(fig,out/'figure13',synthetic)
    fig,axes=plt.subplots(3,2,figsize=(12,10),squeeze=False)
    for i,scenario in enumerate(SCENARIOS):
        selected=[r for r in rows if r['case']['scenario']==scenario]
        raw=[r['metrics']['BE_qos_gated_IPC_sum'] for r in selected if r['metrics']['BE_qos_gated_IPC_sum'] is not None]
        maximum=max(raw) if raw else None
        for n,method in enumerate(METHODS):
            qos=[];ipc=[]
            for app in APPS:
                group=[r for r in selected if r['case']['application']==app and r['case']['method']==method]
                qos.append(np.median([r['metrics']['qos_violation_ratio'] for r in group]) if group else np.nan)
                vals=[r['metrics']['BE_qos_gated_IPC_sum'] for r in group if r['metrics']['BE_qos_gated_IPC_sum'] is not None]
                ipc.append(np.median(vals)/maximum if vals and maximum and maximum>0 else 0. if vals and maximum==0 else np.nan)
            x=np.arange(3)+(n-2)*.15
            axes[i,0].bar(x,qos,.15,label=method,color=colors[method])
            if maximum is not None:axes[i,1].bar(x,ipc,.15,label=method,color=colors[method])
        for k,ax in enumerate(axes[i]):
            ax.set_xticks(range(3),APPS);ax.set_title(scenario);ax.set_ylabel('QoS violation ratio' if k==0 else 'Normalized QoS-gated BE IPC sum')
        if maximum is None:axes[i,1].text(.5,.5,'Not applicable: no BE workload',ha='center',transform=axes[i,1].transAxes)
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc='upper center',ncol=5);fig.tight_layout(rect=(0,0,1,.96));savefig(fig,out/'figure14',synthetic)
    fig,axes=plt.subplots(9,2,figsize=(12,23),squeeze=False)
    for i,(app,scenario) in enumerate((a,s) for a in APPS for s in SCENARIOS):
        for row in rows:
            c=row['case']
            if (c['application'],c['scenario'])!=(app,scenario):continue
            origin=row['summary']['measurement_origin_seconds'];end=c['measurement_seconds']
            actions=sorted(row['actions'],key=lambda a:a['verified_seconds'])
            for col,key,initial in [(0,'to_cores',c['initial_cores']),(1,'to_ways',c['initial_ways'])]:
                x=[0];y=[initial]
                for action in actions:
                    t=action['verified_seconds']-origin
                    if t<0:y[0]=action[key]
                    elif t<=end:x.append(t);y.append(action[key])
                x.append(end);y.append(y[-1]);axes[i,col].step(x,y,where='post',label=c['method'],color=colors[c['method']])
        axes[i,0].set(title=app+' / '+scenario,ylabel='LC CPU cores')
        axes[i,1].set(title=app+' / '+scenario,ylabel='LC LLC ways')
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc='upper center',ncol=5);fig.tight_layout(rect=(0,0,1,.98));savefig(fig,out/'figure15',synthetic)
def savefig(fig,path,synthetic):
    if synthetic:fig.text(.5,.5,'SYNTHETIC PIPELINE CHECK',rotation=30,alpha=.18,ha='center',fontsize=28)
    fig.savefig(str(path)+'.pdf',bbox_inches='tight');fig.savefig(str(path)+'.png',dpi=130,bbox_inches='tight');plt.close(fig)
def main():
    p=argparse.ArgumentParser();p.add_argument('job',type=Path);p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    rows=[]
    for file in args.job.rglob('summary.json'):
        folder=file.parent;s=read(file)
        if s['status']!='passed' or not (folder/'qos_throughput.json').exists():continue
        c=read(folder/'case.json')
        if c.get('phase')!='formal':continue
        rows.append(dict(case=c,summary=s,metrics=read(folder/'qos_throughput.json'),actions=read(folder/'actions.json'),
                         events=read(folder/'driver_events.json')))
    if len({(r['case']['application'],r['case']['scenario'],r['case']['method']) for r in rows})!=45:
        raise RuntimeError('Need all45 accepted method/application/scenario combinations; will not draw an incomplete comparison')
    render(rows,args.out)
if __name__=='__main__':main()
