"""Separate load increases, decreases, unchanged peers and settled-low false alarms."""
import argparse
import json
from pathlib import Path


def rows(path):return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
def alarm(r,c,new=False):
    if c=='EIE':return bool(r['signals'].get('eie_new_alarm' if new else 'eie_alarm'))
    if c=='IIE':return bool(r['iie_new_alarm'] if new else r['iie_policy']['alarm'])
    return bool(r['channels']['stall2_per_instruction'].get('new_alarm' if new else 'alarm'))


def summarize(root):
    plan=json.loads((root/'plan.json').read_text());data=rows(root/'signals.jsonl');events=rows(root/'events.jsonl')
    groups=[]
    for e in events:
        role=e.get('role','unspecified')
        key=(e['at'],role)
        if groups and groups[-1]['key']==key:groups[-1]['events'].append(e)
        else:groups.append(dict(key=key,role=role,events=[e]))
    result={}
    for spec in plan['lcs']:
        app=spec['name'];stream=[r for r in data if r['application']==app]
        ready=next((r['end_seconds'] for r in stream if r['signals']['ucl_ready']),None)
        normal_windows=[]
        if ready is not None:
            first=min((e['begin_seconds'] for e in events),default=plan['duration_seconds'])
            normal_windows.append([ready,first])
            for group in groups:
                if group['role'] not in ('individual_down','joint_down'):continue
                at=max(e['acknowledged_seconds'] for e in group['events'])
                end=min((e['begin_seconds'] for e in events if e['at']>group['key'][0]),default=plan['duration_seconds'])
                if at+45<end:normal_windows.append([at+45,end])
        normal=[r for r in stream if any(a<=r['begin_seconds'] and r['end_seconds']<=b for a,b in normal_windows)]
        scored=[]
        for group in groups:
            at=max(e['acknowledged_seconds'] for e in group['events'])
            start=min(e['begin_seconds'] for e in group['events'])
            own=next((e for e in group['events'] if e['target']==app),None)
            # Joint timing uses the later acknowledgement; individual command times remain in evidence.
            end=min(at+15,plan['duration_seconds'])
            window=[r for r in stream if at<=r['begin_seconds'] and r['end_seconds']<=end]
            before=[r for r in stream if r['end_seconds']<=start]
            channels={}
            for channel in ('EIE','IIE','A'):
                hit=next((r for r in window if alarm(r,channel,True)),None)
                channels[channel]=dict(active_before=alarm(before[-1],channel) if before else None,
                    new_confirmation=hit is not None,delay_seconds=hit['observed_seconds']-at if hit else None,
                    confirmed_frames=sum(alarm(r,channel) for r in window))
            recovery=None
            if group['role'] in ('individual_down','joint_down'):
                count=0
                for r in window:
                    p=r['iie_policy']
                    count=count+1 if p['ready'] and not p['above'] else 0
                    if count>=3:
                        recovery=r['observed_seconds']-at;break
            scored.append(dict(role=group['role'],affected_LCs=[e['target'] for e in group['events']],
                own_input_changed=own is not None,start_seconds=at,events=group['events'],
                window=[at,end],channels=channels,frames=len(window),
                valid_frames=sum(r['signals']['state']=='observed' for r in window),
                downshift_three_not_above_tau_seconds=recovery,
                interpretation='Downshift responses and peer responses are separate from settled-low false alarms'))
        result[app]=dict(first_ready_seconds=ready,normal_windows=normal_windows,normal_frames=len(normal),
            normal_new_confirmations={c:sum(alarm(r,c,True) for r in normal) for c in ('EIE','IIE','A')},events=scored)
    return dict(applications=result,scope='One run with 3 LCs, individual up/down then joint up/down; fixed 3 cores/6 ways each',
        joint_start_note='Commands have measured small skew; common start is latest acknowledgement; detector state is not reset')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run',type=Path);args=parser.parse_args()
    result=summarize(args.run);(args.run/'summary_analysis.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
