"""Explicit lifecycle-only continuation: retain old successes and repeat one technical failure."""
import argparse
import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path
import numpy as np
from run_response import identities,sha,save,cases_for,HERE

OLD_JOB=Path('/home/zhaoanbang/lias_revision/source_response_20261103/runs/run_20261103_He5w5lR8')
OLD_DRIVER='78656235c39996fdfeb440fd4b637e7d971e9ad9d875fec1226c651e4750dfa6'
IMMUTABLE=['protocol.json','metrics.py','perf_frames.py','collector_base.py','freeze_threshold.py']
TECHNICAL_CASE='eval_s401_q1800_cache'


def read(path):return json.loads(path.read_text())


def prepare():
    old=OLD_JOB; old_tau=read(old/'tau.json'); current=identities()
    legacy=old_tau['source_identities']
    if legacy['run_response.py']!=OLD_DRIVER or any(current[k]!=legacy[k] for k in IMMUTABLE):
        raise ValueError('Not an approved lifecycle-only change; recalibration required')
    cal=old/'calibration'
    if not read(cal/'batch_summary.json')['all_passed'] or read(cal/'manifest.json')['source_identities']!=legacy:
        raise ValueError('Original independent calibration is incomplete or mismatched')
    for group in old_tau['groups']:
        for record in group['runs']:
            if sha(cal/record['case']/'summary.json')!=record['summary_sha256']:
                raise ValueError('Original calibration result changed')
    chosen=next(g for g in old_tau['groups'] if g['qps']==old_tau['highest_profiled_safe_qps'])
    values=[v for r in chosen['runs'] for v in r['samples']]
    if not np.isclose(float(np.quantile(values,.95)),old_tau['tau'],rtol=0,atol=1e-14):
        raise ValueError('Frozen tau is inconsistent with original calibration')
    original=old/'evaluation'; p=read(original/'protocol.json'); manifest=read(original/'manifest.json')
    if manifest['source_identities']!=legacy or manifest['tau_sha256']!=sha(old/'tau.json'):
        raise ValueError('Original evaluation identity mismatch')
    canonical=cases_for(read(HERE/'protocol.json'),'evaluation')
    if p['cases']!=canonical:raise ValueError('Original design differs')
    carry=[]; remaining=[]; completed=[]; failures=[]
    for case in canonical:
        folder=original/case['id']; summary=folder/'summary.json'
        if not summary.exists():remaining.append(case);continue
        r=read(summary)
        if r['case']!=case or sha(folder/'captured/lats.bin')!=r['latency_sha256']:
            raise ValueError('Old run identity mismatch')
        completed.append({'id':case['id'],'summary_sha256':sha(summary),'binary_sha256':r['latency_sha256']})
        if r['status']=='passed' and r['failure'] is None and all(r['checks'].values()):
            carry.append(case)
        else:
            bad=[k for k,v in r['checks'].items() if not v]
            if case['id']!=TECHNICAL_CASE or bad!=['normal_application_exit'] or "'kill', '-INT'" not in r['failure']:
                raise ValueError('Different failure requires new review; no automatic continuation')
            failures.append(case['id']);remaining.append(case)
    if len(carry)!=5 or len(remaining)!=19 or failures!=[TECHNICAL_CASE]:
        raise ValueError('Unexpected progress; do not silently change continuation scope')
    adapted=copy.deepcopy(old_tau);adapted['source_identities']=current
    adapted['lineage']={'rule':'lifecycle-only operational amendment; numerical tau and calibration untouched',
                        'original_tau_path':str(old/'tau.json'),'original_tau_sha256':sha(old/'tau.json'),
                        'original_source_identities':legacy,'unchanged_scientific_sources':IMMUTABLE,
                        'change':'Scoped termination accepts only confirmed already-exited perf; explicit return-code/error logging;case subset for continuation'}
    plan={'old_job':str(old),'source_identities':current,'carry':carry,'remaining':remaining,
          'old_completed_identities':completed,'retained_failed_cases':failures,
          'scope':'5oldvalid+19newcases;failed original retained. Two acquisition segments,not a new uninterrupted24run batch.'}
    save(HERE/'tau_reused_v2.json',adapted);save(HERE/'repair_plan.json',plan)
    print(json.dumps({'tau_unchanged':adapted['tau'],'carry':len(carry),'new_cases':len(remaining),'retained_failed':failures}))


def execute(output):
    plan=read(HERE/'repair_plan.json')
    if plan['source_identities']!=identities():raise ValueError('Repair source changed')
    original=Path(plan['old_job'])/'evaluation'
    for record in plan['old_completed_identities']:
        folder=original/record['id']
        if sha(folder/'summary.json')!=record['summary_sha256'] or sha(folder/'captured/lats.bin')!=record['binary_sha256']:
            raise ValueError('Original completed data changed')
    if not output.is_dir() or list(output.glob('acquisition')) or list(output.glob('combined')):
        raise ValueError('Continuation needs a new empty acquisition destination')
    save(output/'continuation_plan.json',plan);save(output/'remaining_cases.json',plan['remaining'])
    acquisition=output/'acquisition'
    subprocess.run([sys.executable,str(HERE/'run_response.py'),'--phase','evaluation','--out',str(acquisition),
                    '--tau',str(HERE/'tau_reused_v2.json'),'--cases-file',str(output/'remaining_cases.json'),'--execute'],check=True)
    subprocess.run([sys.executable,str(HERE/'verify_restoration.py'),str(acquisition)],check=True)
    combined=output/'combined';combined.mkdir()
    shutil.copy2(original/'protocol.json',combined/'protocol.json')
    source_by_id={c['id']:(original,'v1_carried') for c in plan['carry']}
    source_by_id.update({c['id']:(acquisition,'v2_new') for c in plan['remaining']})
    provenance={}
    for c in read(original/'protocol.json')['cases']:
        source,segment=source_by_id[c['id']];folder=source/c['id'];r=read(folder/'summary.json')
        if r['status']!='passed' or not all(r['checks'].values()):raise ValueError('Invalid case cannot enter combined view')
        shutil.copytree(folder,combined/c['id'])
        provenance[c['id']]={'segment':segment,'source_folder':str(folder),'summary_sha256':sha(folder/'summary.json')}
    save(combined/'provenance.json',{'cases':provenance,'retained_failure_folder':str(original/TECHNICAL_CASE),
                                    'original_attempts':6,'new_attempts':19,'valid_unique_cases':24,
                                    'scope':'One original technical failure kept;two source/time segments disclosed. No final-test threshold retuning.'})
    save(combined/'manifest.json',{'mixed_acquisition':True,'source_segments':{
        'v1_carried':read(original/'manifest.json'),'v2_new':read(acquisition/'manifest.json')},
        'numerical_tau':read(HERE/'tau_reused_v2.json')['tau']})
    subprocess.run([sys.executable,str(HERE/'analyze_response.py'),str(combined)],check=True)
    save(combined/'batch_summary.json',{'completed':24,'planned':24,'passed':24,'carried':5,'new':19,
                                       'retained_original_technical_failures':1,'acquisition_segments':2})
    print(json.dumps({'combined_output':str(combined),'carried':5,'new_passed':19,'retained_failed_attempts':1}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.prepare:prepare()
    elif args.out is not None:execute(args.out)
    else:parser.error('Choose --prepare or --out')
