"""Four bounded genuine-alarm RF integration checks; no formal performance batch."""
import hashlib
import json
import os
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
APP_NAME=os.environ.get('LIAS_APPLICATION','xapian')
CORE=ROOT/'core_control_20261103'
PREP=ROOT/'core_abci_20261103'
OLD=ROOT/'source_response_20261103_v2'
TAU=ROOT/'iie_tau_steps_20261106'

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def spec():return read(HERE/'integration_protocol.json')
def parameters(case=None):
    s=spec();app=read(HERE/'app_specs.json')[APP_NAME];m=read(HERE/'models'/APP_NAME/'model_identity.json')
    p=read(CORE/'protocol.json')
    p.update(application=APP_NAME,version=s['version'],role=s['role'],scope=s['scope'],source_spec=s,
             initial_cores=3,max_cores=6,initial_ways=8,max_ways=12,low_qps=app['low_qps'],warmup_seconds=15,
             threads=app['threads'],case_deadline_seconds=480,eie_features=m['eie_features'],iie_features=m['iie_features'],
             input_root='/home/OSML_Artifact/apps/tailbench-v0.9/tailbench.inputs',iie_cpu_step=1)
    p['auxiliary_events']=list(dict.fromkeys(p['auxiliary_events']+s['candidate_features']))
    return p

def cases(phase):
    assert phase=='technical'
    s=spec();a=read(HERE/'app_specs.json')[APP_NAME];rows=[]
    externals=['cpu','cache'] if APP_NAME=='xapian' else ['cpu']
    for ext in externals:
        traffic=ext=='cache';low=a['low_qps'];high=a['high_qps'] if traffic else low
        events=[dict(kind='qps',seconds=60,role='traffic_up' if traffic else 'qps_hold',qps=high),
                dict(kind='pressure',seconds=80,role='external_on',qps=None),
                dict(kind='pressure_stop',seconds=110,role='external_off',qps=None),
                dict(kind='qps',seconds=125,role='traffic_down' if traffic else 'qps_hold_end',qps=low)]
        rows.append(dict(id=f'technical_{APP_NAME}_{ext}_C_s{s["technical_seed"]}',application=APP_NAME,
                         stage='closedloop',mode='C',observer=False,with_be=False,technical_probe=False,
                         seed=s['technical_seed'],external=ext,traffic=traffic,
                         layout='shared8' if ext=='cache' else 'private',cores=3,ways=8,
                         switch_seconds=60,high_qps=high,high_seconds=90,nominal_roi_seconds=150,
                         expected_requests=low*150+(high-low)*65,events=events,diagnostic_rf_times=[]))
    for i,c in enumerate(rows):c.update(ordinal=i+1,planned=len(rows))
    return rows
def validate_cases(rows,phase):assert rows==cases(phase)
