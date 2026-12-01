"""Prespecified15/30s source-event evaluation helpers, unchanged."""
import math
import numpy as np

def event_metrics(frames,name,event,at,horizon,exit_time,coverage=.8):
    selected=[f for f in frames if 'source_detectors' in f and f['begin_seconds']>=at and f['end_seconds']<=at+horizon]
    ready=[f for f in selected if f['source_detectors'][name]['ready']]
    prior=[f for f in frames if 'source_detectors' in f and f['observed_seconds']<at and f['source_detectors'][name]['ready']]
    seconds=sum(f['interval_seconds'] for f in ready);known=exit_time>=at+horizon and seconds/horizon>=coverage
    local=0;last=None;first=fresh=None
    for f in selected:
        d=f['source_detectors'][name]
        if last is not None and f['begin_seconds']-last>.05:local=0
        local=local+1 if d.get('above') and d['ready'] else 0;last=f['end_seconds']
        if local>=3 and d['alarm'] and f['observed_seconds']<=at+horizon:
            if first is None:first=f['observed_seconds']-at
            if d['new_alarm'] and fresh is None:fresh=f['observed_seconds']-at
    return {'event':event,'event_seconds':at,'candidate':name,'horizon_seconds':horizon,
        'status':'observed' if known else 'unknown_coverage','time_coverage':min(1.,seconds/horizon),
        'ready_frames':len(ready),'carryin_alarm':bool(prior and prior[-1]['source_detectors'][name]['alarm']),
        'postevent_confirmation':first is not None,'fresh_confirmation':fresh is not None,
        'confirmation_delay_seconds':first,'fresh_delay_seconds':fresh}

def match_events(predictions,truths,horizon=15.,eligible_pairs=None):
    used=set();matches=[];unmatched=[]
    for prediction in sorted(predictions):
        eligible=[i for i,t in enumerate(truths) if i not in used and t<=prediction<=t+horizon
                  and (eligible_pairs is None or any(math.isclose(t,a,abs_tol=1e-9) and math.isclose(prediction,b,abs_tol=1e-9) for a,b in eligible_pairs))]
        if eligible:
            index=min(eligible,key=lambda i:truths[i]);used.add(index)
            matches.append({'truth_seconds':truths[index],'prediction_seconds':prediction,'delay_seconds':prediction-truths[index]})
        else:unmatched.append(prediction)
    return {'TP':len(matches),'FP':len(unmatched),'FN':len(truths)-len(used),'matches':matches,'unmatched':unmatched}

def negative_windows(frames,predictions,truths,roi,exit_time,end=240):
    rows=[]
    for offset in range(45,end-14,15):
        a,b=roi+offset,roi+offset+15
        if any(a<t+15 and b>t for t in truths):continue
        ready=[f for f in frames if f['begin_seconds']>=a and f['end_seconds']<=b and f['channel']['ready']]
        coverage=sum(f['interval_seconds'] for f in ready)/15
        known=exit_time>=b and coverage>=.8
        rows.append({'begin_seconds':a,'end_seconds':b,'coverage':min(1.,coverage),'known':known,
                     'new_alarm':any(a<=x<b for x in predictions)})
    return rows

