"""Prospective fixed-resource IIE/EIE/A plus frozen SVM mixed-source experiment."""
import json
import hashlib
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
CORE=ROOT/'core_control_20261103'
LOAD=ROOT/'load_only_20261104'
PRIOR=ROOT/'iie_policy_20261104_v2'
SOURCES=['protocol.json','design.py','support.py','actor.py','pressure.py','monitoring.py','driver.py','engine.py',
         'signals.py','pmu.py','shadow.py','svm_inference.py','export_svm.py','svm_arrays.npz','SVM_candidate.joblib',
         'portable_parity_fixture.npz','model_identity.json','reference.py','audit.py','analyze.py','event_metrics.py',
         'run_batch.py','verify_ready.py','check_offline.py','local_verify.py','launch_guard.py',
         'start.sh','tmux_run.sh','run_all.sh','run_smoke.sh','status.sh','README.md','build_origin.json']
FEATURES=['cpu_clk_unhalted.ref_xclk','ref-cycles','cpu-migrations','dtlb_load_misses.walk_completed_2m_4m',
          'page_walker_loads.dtlb_l2','task-clock','cpu_clk_unhalted.ref_tsc','bus-cycles',
          'cpu_clk_unhalted.ref_xclk_any','cycle_activity.cycles_l1d_miss']

def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def save(p,v):Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def spec():return read(HERE/'protocol.json')
def main_features():
    p=read(CORE/'protocol.json')
    return list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
def joint_features():return list(dict.fromkeys(FEATURES+main_features()))
def parameters(case=None):
    s=spec();p=read(CORE/'protocol.json')
    p.update(version=s['version'],source_spec=s,initial_cores=3,max_cores=3,initial_ways=8,max_ways=8,
             low_qps=600,warmup_seconds=15,case_deadline_seconds=480,iie_cpu_step=0)
    return p

def cases(phase):
    s=spec();out=[]
    if phase=='smoke':
        cells=[(False,'none'),(True,'cpu'),(True,'cache'),(True,'memory')];seeds=[s['smoke_seed']];timing=s['technical_timing']
    elif phase=='evaluation':
        cells=[(False,'none'),(True,'none')]+[(False,e) for e in ['cpu','cache','memory']]+[(True,e) for e in ['cpu','cache','memory']]
        seeds=s['evaluation_seeds'];timing=s['timing']
    else:raise ValueError(phase)
    for si,seed in enumerate(seeds):
        order=cells[si:]+cells[:si]
        for traffic,ext in order:
            group='mixed' if traffic and ext!='none' else 'traffic' if traffic else 'external' if ext!='none' else 'normal'
            events=[dict(kind='qps',seconds=timing['up'],role='traffic_up' if traffic else 'sham',qps=1800 if traffic else 600),
                    dict(kind='qps',seconds=timing['down'],role='traffic_down' if traffic else 'sham',qps=600)]
            if ext!='none':events += [dict(kind='pressure',seconds=timing['on'],role='external_on',qps=None),dict(kind='pressure_stop',seconds=timing['off'],role='external_off',qps=None)]
            events.sort(key=lambda e:e['seconds'])
            expected=600*timing['end']+(1200*(timing['down']-timing['up']) if traffic else 0)
            out.append(dict(id=f'{phase}_{group}_{ext}_s{seed}',group=group,traffic=traffic,external=ext,seed=seed,
                qps=600,cores=3,ways=8,layout='shared8' if ext=='cache' else 'private',events=events,
                nominal_roi_seconds=timing['end'],expected_requests=expected,warmup_requests=9000,
                ordinal=len(out)+1,planned=len(cells)*len(seeds)))
    if phase=='evaluation':assert len(out)==24 and sum(c['expected_requests'] for c in out)==5184000
    else:assert len(out)==4 and sum(c['expected_requests'] for c in out)==594000
    return out

def label_frame(f,case,roi,ready,stopped,events):
    """Evaluation metadata only, based on acknowledged input changes; never detector inputs."""
    b,e=f['begin_seconds'],f['end_seconds'];g=spec()['guard_seconds']
    if roi is None or b<roi+45 or e>roi+case['nominal_roi_seconds']-2:
        return dict(scored=False,traffic_label=None,external_label=None,context='unselected')
    qevents=[x for x in events if x['kind']=='qps']
    boundaries=[x['observed_seconds'] for x in qevents]+([ready,stopped] if ready is not None and stopped is not None else [])
    if any(b<t+g and e>t-g for t in boundaries):
        return dict(scored=False,traffic_label=None,external_label=None,context='transition')
    q=600
    for x in qevents:
        if x['observed_seconds']<=b:q=x['requested_qps']
    high=int(q>600)
    active=ready is not None and b>=ready and (stopped is None or e<=stopped)
    ext={'none':0,'cpu':1,'cache':2,'memory':3}[case['external']] if active else 0
    context='mixed' if high and ext else 'traffic_only' if high else 'external_only' if ext else 'normal'
    if stopped is not None and b>=stopped and ext==0:context='after_withdrawal_high' if high else 'after_withdrawal_low'
    return dict(scored=True,traffic_label=high,external_label=ext,context=context)
