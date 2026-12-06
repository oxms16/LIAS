"""Parameterized scalar detectors on immutable fixed-resource traces; no I/O actions."""
import gzip,math,time
from collections import Counter,deque,defaultdict
from datetime import datetime,timezone
import numpy as np
from common import *
CHANNELS={'EIE':'external_on','A':'external_on','IIE':'traffic_up'}
class Channel:
    def __init__(self,features,W=20,alpha=.3,L=3.,k=3,denominator=None,fixed=False):
        self.features=features;self.W=W;self.alpha=alpha;self.L=L;self.k=k;self.den=denominator;self.fixed=fixed
        self.prefix=[];self.base=None;self.anchor=None;self.z=None;self.window=deque(maxlen=W);self.count=0;self.previous=False;self.last=None
    def update(self,f):
        r=f['rates'];good=f['valid'] and all(k in r and math.isfinite(r[k]) and r[k]>=0 for k in self.features)
        good=good and (self.den is None or r.get(self.den,0)>0)
        if not good:self.count=0;self.previous=False;self.last=None;return dict(state='invalid',ready=False)
        if self.last is not None and f['begin_seconds']-self.last>.05:self.count=0;self.previous=False
        self.last=f['end_seconds']
        if self.base is None:
            self.prefix.append(r)
            if len(self.prefix)<20:return dict(state='fitting',ready=False)
            self.anchor=float(np.mean([v[self.den] for v in self.prefix])) if self.den else None
            self.base={k:float(np.mean([v[k]*(self.anchor/v[self.den] if self.den else 1.) for v in self.prefix])) for k in self.features}
            return dict(state='baseline_ready',ready=False)
        terms=[(r[k]*(self.anchor/r[self.den] if self.den else 1.)-self.base[k])/max(self.base[k],1.) for k in self.features]
        raw=float(np.mean(np.abs(terms)));self.z=raw if self.z is None else self.alpha*raw+(1-self.alpha)*self.z;self.window.append(raw)
        dynamic=float(np.mean(self.window))+self.L*(float(np.std(self.window))+1e-6)*math.sqrt(self.alpha/(2-self.alpha));threshold=.15 if self.fixed else dynamic
        ready=len(self.window)==self.W;above=bool(ready and self.z>threshold);self.count=self.count+1 if above else 0;alarm=self.count>=self.k
        out=dict(state='observed',ready=ready,value=self.z,raw=raw,threshold=threshold,above=above,streak=self.count,alarm=alarm,new_alarm=alarm and not self.previous)
        self.previous=alarm;return out
def common_iie(frames,p):
    keys=list(dict.fromkeys(p['eie_features']+p['iie_features']));prefix=[];base=None;values=[];raw_window=deque(maxlen=20)
    for f in frames:
        r=f['rates'];good=f['valid'] and all(k in r and math.isfinite(r[k]) and r[k]>=0 for k in keys)
        if not good:values.append(dict(state='invalid',ready=False));continue
        if base is None:
            prefix.append(r)
            if len(prefix)<20:values.append(dict(state='fitting',ready=False));continue
            base={k:sum(x[k] for x in prefix)/20 for k in keys};values.append(dict(state='baseline_ready',ready=False));continue
        terms={k:(r[k]-base[k])/max(base[k],1.) for k in keys};raw_window.append(sum(abs(terms[k]) for k in p['eie_features'])/10)
        value=sum(terms[k] for k in p['iie_features'])/10;assert math.isclose(value,f['signals']['iie'],abs_tol=1e-11,rel_tol=1e-11)
        values.append(dict(state='observed',ready=len(raw_window)==20,value=value))
    return values
def replay(frames,p,config):
    e=Channel(p['eie_features'],**{k:config[k] for k in ['W','alpha','L','k','fixed']});a=Channel(p['source_spec']['candidate_features'],denominator='instructions')
    c=common_iie(frames,p);rows=[];count=0;previous=False;last=None;tau=p['tau']*config['tau_multiplier']
    for f,v in zip(frames,c):
        channels={'EIE':e.update(f),'A':a.update(f)};ready=bool(v['ready'] and f['valid'])
        if last is not None and f['begin_seconds']-last>.05:count=0;previous=False
        above=bool(ready and v.get('value')>tau);count=count+1 if above else 0;alarm=bool(ready and count>=config['k'])
        channels['IIE']=dict(state=v['state'],ready=ready,value=v.get('value'),threshold=tau,above=above,streak=count,alarm=alarm,new_alarm=alarm and not previous)
        previous=alarm;last=f['end_seconds'] if f['valid'] else None
        if config['id']=='default':
            for name,key in [('EIE','original10'),('A','stall2_per_instruction')]:
                old=f['source_detectors'][key];new=channels[name]
                for k in ['state','ready','above','streak','alarm','new_alarm']:
                    if k in old:assert old[k]==new[k],(name,k)
                for k,oldk in [('raw','raw'),('value','value'),('threshold','ucl')]:
                    if oldk in old:assert math.isclose(new[k],old[oldk],rel_tol=1e-11,abs_tol=1e-11)
            old=f['iie_observer'];new=channels['IIE']
            for k in ['ready','above','streak','alarm','new_alarm']:assert old[k]==new[k],k
        rows.append({k:f[k] for k in ['stream_frame_id','begin_seconds','end_seconds','observed_seconds','interval_seconds','valid']}|dict(channels=channels))
    return rows
def controlled_events(driver,s):
    return [dict(e,at=s['pressure_ready_seconds'] if e['kind']=='pressure' else s['pressure_stop_seconds'] if e['kind']=='pressure_stop' else e['observed_seconds']) for e in driver]
def state_at(events,t):
    qps=600;ext=False
    for e in events:
        if e['at']>t:continue
        if e['kind']=='qps':qps=e['requested_qps']
        elif e['kind']=='pressure':ext=True
        elif e['kind']=='pressure_stop':ext=False
    return qps,ext
def event_score(rows,ch,t,h,exit_time):
    selected=[f for f in rows if f['begin_seconds']>=t and f['end_seconds']<=t+h];ready=[f for f in selected if f['channels'][ch]['ready']]
    coverage=sum(f['interval_seconds'] for f in ready)/h;known=exit_time>=t+h and coverage>=.8
    prior=[f for f in rows if f['observed_seconds']<t and f['channels'][ch]['ready']]
    return dict(known=known,coverage=min(1.,coverage),carryin=bool(prior and prior[-1]['channels'][ch].get('alarm')))
def score(rows,c,s,events,config,h):
    results=[];event_rows=[];recovery=[];states=[]
    for ch,target in CHANNELS.items():
        truth=[e['at'] for e in events if e['role']==target];known=[];unknown=[]
        for t in truth:
            m=event_score(rows,ch,t,h,s['LC_exit_seconds']);(known if m['known'] else unknown).append(t);event_rows.append(dict(channel=ch,target=target,event_seconds=t,**m))
        predictions=[f['observed_seconds'] for f in rows if f['channels'][ch].get('new_alarm') and s['roi_seconds']<=f['observed_seconds']<=s['roi_seconds']+240]
        ignored=[x for x in predictions if any(t<=x<=t+h for t in unknown)];predictions=[x for x in predictions if x not in ignored]
        used=set();delays=[];fp=0
        for x in sorted(predictions):
            ts=[t for t in known if t not in used and t<=x<=t+h]
            if ts:t=min(ts);used.add(t);delays.append(x-t)
            else:fp+=1
        nw=[]
        for offset in range(45,226,15):
            b=s['roi_seconds']+offset;e=b+15
            if any(b<t+15 and e>t for t in truth):continue
            cov=sum(f['interval_seconds'] for f in rows if f['begin_seconds']>=b and f['end_seconds']<=e and f['channels'][ch]['ready'])/15
            ok=s['LC_exit_seconds']>=e and cov>=.8
            nw.append(dict(known=ok,alarm=any(b<=x<e for x in predictions)))
        results.append(dict(channel=ch,target=target,TP=len(used),FP=fp,FN=len(known)-len(used),unknown_positive=len(unknown),ignored_predictions=len(ignored),
            known_negative=sum(x['known'] for x in nw),false_alarm_windows=sum(x['known'] and x['alarm'] for x in nw),unknown_negative=sum(not x['known'] for x in nw),delays=delays,
            first_ready_roi=next((f['observed_seconds']-s['roi_seconds'] for f in rows if f['channels'][ch]['ready']),None)))
        if h==15:
            grouped=defaultdict(lambda:dict(full_seconds=0.,ready_seconds=0.,alarm_seconds=0.,above_seconds=0.,frames=0))
            for f in rows:
                if f['end_seconds']>s['roi_seconds']+240 or not f['valid'] or any(f['begin_seconds']<e['at']+2 and f['end_seconds']>e['at']-2 for e in events):continue
                q,e=state_at(events,f['begin_seconds']);q2,e2=state_at(events,f['end_seconds'])
                if (q,e)!=(q2,e2):continue
                context='mixed' if q>600 and e else 'QPS_only' if q>600 else 'external_only' if e else 'normal'
                g=grouped[context];g['full_seconds']+=f['interval_seconds'];g['frames']+=1;v=f['channels'][ch]
                if v['ready']:g['ready_seconds']+=f['interval_seconds'];g['alarm_seconds']+=f['interval_seconds']*bool(v.get('alarm'));g['above_seconds']+=f['interval_seconds']*bool(v.get('above'))
            states.extend(dict(channel=ch,context=k,**v) for k,v in grouped.items())
            for e in events:
                if e['role'] not in ['external_off','traffic_down']:continue
                at=e['at'];m=event_score(rows,ch,at,30,s['LC_exit_seconds']);n=0;last=None;clear=None
                for f in rows:
                    if f['begin_seconds']<at or f['end_seconds']>at+30:continue
                    if last is not None and f['begin_seconds']-last>.05:n=0
                    v=f['channels'][ch];n=n+1 if v['ready'] and not v.get('above',False) else 0;last=f['end_seconds']
                    if n>=3 and clear is None:clear=f['observed_seconds']-at
                q,ex=state_at(events,at+1e-8);recovery.append(dict(channel=ch,event=e['role'],known=m['known'],coverage=m['coverage'],clear_delay_seconds=clear,remaining_qps=q,remaining_external=ex))
    return results,event_rows,states,recovery
def main():
    plan=read(BASE/'plan.json');assert all(sha(ROOT/n)==h for n,h in plan['inputs'].items());p=read(SOURCE/'protocol.json')
    out=BASE/'sensitivity';out.mkdir(exist_ok=False);started=time.monotonic();all_scores=[];all_events=[];all_states=[];all_recovery=[]
    code={f.name:sha(f) for f in HERE.glob('*.py')};save(out/'code_identity.json',code)
    with gzip.open(out/'replays.jsonl.gz','wt',encoding='utf-8') as stream:
        for c in p['cases']:
            d=SOURCE/c['id'];s=read(d/'summary.json');frames=[json.loads(l) for l in (d/'frames.jsonl').read_text().splitlines() if '"source_detectors"' in l];events=controlled_events(read(d/'driver_events.json'),s)
            for config in plan['configurations']:
                rows=replay(frames,p,config);stream.write(json.dumps(dict(case=c['id'],config=config['id'],rows=rows),separators=(',',':'))+'\n')
                meta={k:c[k] for k in ['id','seed','group','external','order','high_qps']};meta['config']=config['id']
                for h in [15,30]:
                    scores,evs,states,recovery=score(rows,c,s,events,config,h)
                    all_scores.extend(meta|dict(horizon=h)|v for v in scores);all_events.extend(meta|dict(horizon=h)|v for v in evs)
                    all_states.extend(meta|v for v in states);all_recovery.extend(meta|v for v in recovery)
            print(c['id'],'12/12',flush=True)
    aggregate=[]
    for config in plan['configurations']:
        for h in [15,30]:
            for ch in CHANNELS:
                xs=[x for x in all_scores if x['config']==config['id'] and x['horizon']==h and x['channel']==ch];tp,fp,fn=[sum(x[k] for x in xs) for k in ['TP','FP','FN']];delays=[v for x in xs for v in x['delays']]
                nums={k:sum(x[k] for x in xs) for k in ['unknown_positive','ignored_predictions','known_negative','false_alarm_windows','unknown_negative']}
                aggregate.append(dict(config=config['id'],horizon=h,channel=ch,TP=tp,FP=fp,FN=fn,precision=tp/(tp+fp) if tp+fp else None,recall=tp/(tp+fn) if tp+fn else None,F1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None,
                    delays_detected_median=float(np.median(delays)) if delays else None,nononset_window_FPR=nums['false_alarm_windows']/nums['known_negative'] if nums['known_negative'] else None,**nums))
    old=read(SOURCE/'analysis/analysis.json')['aggregate']
    for ch,name in [('EIE','original10'),('A','stall2_per_instruction'),('IIE','IIE')]:
        b=next(x for x in old if x['channel']==name);n=next(x for x in aggregate if x['config']=='default' and x['horizon']==15 and x['channel']==ch)
        assert (n['TP'],n['FP'],n['FN'])==(b['actual_edge_TP'],b['actual_edge_FP'],b['actual_edge_FN'])
        assert n['known_negative']==b['valid_negative_windows'] and n['unknown_negative']==b['unknown_negative_windows']
    save(out/'results.json',dict(passed=True,physical_runs=45,replays=540,aggregate=aggregate,per_run=all_scores,events=all_events,states=all_states,recovery=all_recovery,
        default_matches_historical=True,source_identity_unchanged=all(sha(ROOT/n)==h for n,h in plan['inputs'].items()),elapsed_seconds=time.monotonic()-started))
    print('540 replays completed;default matches historical event counts')
if __name__=='__main__':main()
