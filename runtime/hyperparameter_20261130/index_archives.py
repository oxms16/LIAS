"""Index existing qualified archive layouts without changing any raw file."""
import argparse
from pathlib import Path
from protocol import FORMULA, read, sha, write

def index(calibration,evaluation):
    cp=read(calibration/'protocol.json');ep=read(evaluation/'protocol.json')
    cal=[];tests=[];excluded=[]
    for c in cp['cases']:
        folder=(calibration/c['id']).resolve();s=read(folder/'summary.json')
        cal.append(dict(folder=str(folder),qps=c['high_qps'],seed=c['seed'],
                        archived_rf_calls=s.get('RF_calls',0),
                        start=s['qps_write_seconds']+FORMULA['calibration_guard_s'],end=s['LC_exit_seconds']))
    for c in ep['cases']:
        if c['interval_ms']!=1000:
            excluded.append(dict(case=c['id'],reason='Replay scans detector settings at actual 1-second sampling; no resampling'))
            continue
        folder=(evaluation/c['id']).resolve();s=read(folder/'summary.json')
        events=read(folder/'driver_events.json');previous=600;up=[]
        for e in sorted(events,key=lambda x:x['observed_seconds']):
            if e['kind']=='qps':
                if e['requested_qps']>previous:up.append(e['observed_seconds'])
                previous=e['requested_qps']
        pressure=s.get('pressure_ready_seconds')
        if pressure is None:
            pressure=next((e['observed_seconds'] for e in events if e['kind']=='pressure'),None)
        onsets=up+([pressure] if pressure is not None else [])
        start=s['roi_seconds']+40
        end=min(onsets)-10 if onsets else s['LC_exit_seconds']
        tests.append(dict(folder=str(folder),seed=c['seed'],profile=c['input'],qps_events=up,
            pressure_events=[pressure] if pressure is not None else [],normal_windows=[[start,end]] if end>start else []))
    return dict(schema=1,calibration=cal,evaluation=tests,excluded=excluded,
        protocol_sources={str(calibration/'protocol.json'):sha(calibration/'protocol.json'),
                          str(evaluation/'protocol.json'):sha(evaluation/'protocol.json')},
        normal_rule='After ROI+40s until 10s before first rise/pressure; normal controls through exit; no recovery window assumed normal')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--calibration',type=Path,required=True)
    p.add_argument('--evaluation',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();result=index(a.calibration,a.evaluation)
    if a.out.exists():raise FileExistsError(a.out)
    write(a.out,result);print(a.out)
