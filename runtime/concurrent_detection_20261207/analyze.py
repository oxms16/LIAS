"""Summarize every event without equating injection with effective contention."""
import argparse
import json
from pathlib import Path


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def summarize(root):
    p = json.loads((root/'plan.json').read_text())
    signals, frames, events = (rows(root/name) for name in ('signals.jsonl','frames.jsonl','events.jsonl'))
    onsets = [e for e in events if e['kind'] != 'stop']
    if len(p['lcs']) == 1 and {s['kind'] for s in p['workers']} == {'FM','SC'}:
        starts = [e for e in events if e['kind'] == 'start']
        if len(starts) == 2:
            onsets = [dict(kind='mixed_BE_start', target='FM+SC',at=max(e['at'] for e in starts),
                begin_seconds=min(e['begin_seconds'] for e in starts),
                acknowledged_seconds=max(e['acknowledged_seconds'] for e in starts),
                individual_start_events=starts)]
    by_app = {}
    first_event = min((e['begin_seconds'] for e in events),default=p['duration_seconds'])
    for spec in p['lcs']:
        app = spec['name']
        observed = [r for r in signals if r['application']==app]
        raw = [r for r in frames if r['application']==app]
        readiness = next((r['end_seconds'] for r in observed if r['signals']['ucl_ready']),None)
        baseline = [r for r in observed if readiness is not None and readiness <= r['end_seconds'] < first_event]
        def alarm(r, channel, new=False):
            if channel=='EIE': return bool(r['signals'].get('eie_new_alarm' if new else 'eie_alarm'))
            if channel=='IIE': return bool(r['iie_new_alarm'] if new else r['iie_policy']['alarm'])
            return bool(r['channels']['stall2_per_instruction'].get('new_alarm' if new else 'alarm'))
        event_results=[]
        for event in onsets:
            # Stop events are retained in raw logs; this summary focuses on pressure onset/QPS changes.
            if event['kind']=='stop': continue
            at=event['acknowledged_seconds']
            end=min(at+p['evaluation_window_seconds'],p['duration_seconds'])
            # Keep windows from crossing the next distinct scheduled manipulation.
            next_event=min((e['begin_seconds'] for e in events if e['at']>event['at']),default=end)
            end=min(end,next_event)
            window=[r for r in observed if at<=r['begin_seconds'] and r['end_seconds']<=end]
            before=[r for r in observed if r['end_seconds']<=event['begin_seconds']]
            valid=sum(r['signals'].get('state')=='observed' for r in window)
            channels={}
            for channel in ('EIE','IIE','A'):
                previous=alarm(before[-1],channel) if before else None
                hit=next((r for r in window if alarm(r,channel,True)),None)
                channels[channel]=dict(active_before_event=previous,new_confirmation=hit is not None,
                    delay_seconds=hit['observed_seconds']-at if hit else None,
                    alarm_frames=sum(alarm(r,channel) for r in window))
            event_results.append(dict(event=event,window=[at,end],observed_frames=len(window),
                valid_signal_frames=valid,coverage_fraction=valid/(end-at) if end>at else None,
                channels=channels,
                interpretation='Injection is an input manipulation; effective contention requires independent evidence.'))
        by_app[app]=dict(frames=len(raw),valid_perf_frames=sum(r['valid'] and r['full_interval'] for r in raw),
            first_ucl_ready_seconds=readiness,
            baseline_ready_frames=len(baseline),
            baseline_new_confirmations={c:sum(alarm(r,c,True) for r in baseline) for c in ('EIE','IIE','A')},
            events=event_results)
    return dict(applications=by_app,status=json.loads((root/'status.json').read_text()),
        limitation='No resource adaptation, no RF localization, no cross-NUMA claim; periodic raw reports remain separate.',
        multi_be_note='FM/SC start acknowledgements are recorded separately. Shared-active interval starts at the later acknowledgement.')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run',type=Path);args=parser.parse_args()
    result=summarize(args.run)
    (args.run/'summary.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,indent=2))
