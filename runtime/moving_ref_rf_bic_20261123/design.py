"""Three-application B/I/C inputs with the agreed RF and moving-reference method."""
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
def allocation(r):
    value=3;last=r['roi_seconds'];total=0.
    for action in r['actions']:
        total+=value*(action['verified_seconds']-last);value=action['to_cores'];last=action['verified_seconds']
    return total+value*(r['LC_exit_seconds']-last)
def parameters(case=None):
    s=spec();app=read(HERE/'app_specs.json')[APP_NAME];m=read(HERE/'models'/APP_NAME/'model_identity.json')
    p=read(CORE/'protocol.json')
    p.update(application=APP_NAME,version=s['version'],role=s['role'],scope=s['scope'],source_spec=s,
             initial_cores=3,max_cores=6,initial_ways=8,max_ways=12,low_qps=app['low_qps'],warmup_seconds=15,
             threads=app['threads'],case_deadline_seconds=480,eie_features=m['eie_features'],iie_features=m['iie_features'],
             input_root='/home/OSML_Artifact/apps/tailbench-v0.9/tailbench.inputs',iie_cpu_step=1)
    p['auxiliary_events']=list(dict.fromkeys(p['auxiliary_events']+s['candidate_features']))
    return p

def bic_case(seed, mode, kind, timing, phase):
    app = read(HERE / 'app_specs.json')[APP_NAME]
    low, high = app['low_qps'], app['high_qps']
    traffic = kind.startswith('traffic')
    external = 'none' if kind == 'traffic' else kind.removeprefix('traffic_')
    events = [dict(kind='qps', seconds=timing['up'], role='traffic_up' if traffic else 'qps_hold',
                   qps=high if traffic else low)]
    if external != 'none':
        events.extend([dict(kind='pressure', seconds=timing['on'], role='external_on', qps=None),
                       dict(kind='pressure_stop', seconds=timing['off'], role='external_off', qps=None)])
    events.append(dict(kind='qps', seconds=timing['down'], role='traffic_down' if traffic else 'qps_hold_end', qps=low))
    events.sort(key=lambda event: event['seconds'])
    total = low * timing['end'] + (high - low) * (timing['down'] - timing['up']) if traffic else low * timing['end']
    return dict(id=f'{phase}_{APP_NAME}_{kind}_{mode}_s{seed}', application=APP_NAME, stage='closedloop', mode=mode,
                observer=False, with_be=False, technical_probe=False, seed=seed, external=external, traffic=traffic,
                layout='shared8' if external == 'cache' else 'private', cores=3, ways=8,
                switch_seconds=timing['up'], high_qps=high if traffic else low,
                high_seconds=timing['end'] - timing['up'], nominal_roi_seconds=timing['end'],
                expected_requests=total, events=events, diagnostic_rf_times=[])


def cases(phase):
    config = spec()
    rows = []
    if phase == 'technical':
        rows.append(bic_case(config['technical_seed'], 'C', 'traffic_cpu',
                             config['technical_timing'][APP_NAME], phase))
    elif phase == 'evaluation':
        setup = config['evaluation'][APP_NAME]
        for seed_index, seed in enumerate(setup['seeds']):
            for input_index, kind in enumerate(setup['inputs']):
                modes = ['B', 'I', 'C']
                offset = (seed_index + input_index) % 3
                for mode in modes[offset:] + modes[:offset]:
                    rows.append(bic_case(seed, mode, kind, setup['timing'], phase))
    else:
        raise ValueError(phase)
    for index, case in enumerate(rows):
        case.update(ordinal=index + 1, planned=len(rows))
    return rows
def validate_cases(rows,phase):assert rows==cases(phase)
