"""Resume unchanged technical inputs after a lifecycle-only deployment repair.

Reuses independently reviewed successes; the retained failed OSML attempt is not
relabelled. No imports start workloads. Explicit main holds the experiment lock.
"""
import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'runtime_source'));sys.path.insert(0,str(ROOT))

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,value):
    path=Path(path);temp=path.with_suffix('.writing')
    temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temp.replace(path)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def required_refs(specs):
    return {f'LC:{name}:{q}' for name,s in specs.items() for q in {s['low_qps'],s['high_qps']}}|{'BE:'+k for k in ['cpu','cache','memory']}

def validate_refs(refs,specs):
    needed=required_refs(specs)
    if set(refs)!=needed or any(not math.isfinite(float(refs[k])) or float(refs[k])<=0 for k in needed):
        raise ValueError('All nine genuine matching independent IPC references required')

def technical_plan(payload):
    rows=[]
    for app in ['xapian','moses','img-dnn']:
        for method in ['Lias','PARTIES','CLITE','OSML+','Orchid']:
            case=dict(next(c for c in payload['cases'] if c['application']==app and c['method']==method and c['scenario']=='qps_external'))
            case.update(id=f'technical_{app}_{method.replace("+","plus")}',seed=7751)
            rows.append(case)
    reused=rows[:3]
    remaining=rows[3:]
    assert len(reused)==3 and len(remaining)==12 and remaining[0]['method']=='OSML+'
    return reused,remaining

def semantic(case,stored=False):
    result={k:case[k] for k in ['application','method','seed','scenario','initial_cores','initial_ways',
        'threads','qos_ms','precondition_seconds','measurement_seconds','expected_measurement_requests','pressure_events']}
    trace=case['qps_trace']
    result['qps_trace']=[[t-case['precondition_seconds'] if stored and t else t,q] for t,q in trace]
    return result

def accepted_old(folder,template):
    result=read(folder/'summary.json');restoration=read(folder/'restoration.json')
    if result['status']!='passed' or restoration.get('passed') is not True or restoration.get('cleanup_errors'):
        raise ValueError('Failed/unrestored historical attempt cannot be reused')
    assert semantic(read(folder/'case.json'),True)==semantic(template)

def provenance(folder):
    return {'path':str(folder),'files':{p.relative_to(folder).as_posix():sha(p)
            for p in sorted(folder.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}}

def verify_algorithms(oldroot):
    from formal_phase import source_identity
    current=source_identity();old=source_identity(oldroot)
    allowed={'system_engine.py','telemetry.py','launch_ready.py','formal_phase.py','lifecycle.py'}
    names=[n for n in old if n in current and n not in allowed and
        (n in ('pressure.py','modern_policy.py','osml_plus_adapter.py','orchid_adapter.py','telemetry_mapping.py','baseline_policy.py')
         or n.startswith(('runtime_source/','osml_plus_models/')))]
    if not names:raise ValueError('No historical algorithms/models to verify')
    changed=[n for n in names if current[n]!=old[n]]
    if changed:raise ValueError('Algorithm/model change is not lifecycle-only: '+str(changed))
    return {n:current[n] for n in names}

def resolve_reference_source(job,name):
    seen=set()
    while True:
        if str(job) in seen:raise ValueError('Reference provenance cycle')
        seen.add(str(job));folder=job/name
        if folder.exists():return folder
        job=Path(read(job/'reference_reuse.json')['source'])

def verify_references(oldjob,refs,specs):
    import numpy as np
    from perf_frames import PerfFrames
    validate_refs(refs,specs);sources={}
    for key,value in refs.items():
        if key.startswith('LC:'):
            _,app,q=key.split(':');folder=resolve_reference_source(oldjob,f'isolated_{app}_q{q}')
            summary=read(folder/'summary.json');case=read(folder/'case.json')
            assert summary['status']=='passed' and read(folder/'restoration.json')['passed']
            assert (case['initial_cores'],case['initial_ways'])==(6,12) and case['qps_trace'][0][1]==int(q)
            samples=[json.loads(line) for line in (folder/'modern_telemetry.jsonl').read_text().splitlines() if line.strip()]
            vals=[s['lc_ipc'] for s in samples if s['observed_seconds']>=summary['measurement_origin_seconds']]
            assert len(vals)>=20
            recomputed=float(np.mean(vals))
        else:
            kind=key.split(':')[1];folder=resolve_reference_source(oldjob,'isolated_BE_'+kind)
            assert read(folder/'restoration.json')['passed']
            worker_means=[]
            for session in read(folder/'pressure_perf_sessions.json'):
                if session['kind']!=kind:continue
                frames=PerfFrames(folder/session['folder']/'events.txt',['cycles','instructions'],10.).poll()
                vals=[f['events']['instructions']['count']/f['events']['cycles']['count'] for f in frames
                      if f['valid'] and .8<=f['interval_seconds']<=1.5 and f['events']['cycles']['count']>0]
                assert len(vals)>=25;worker_means.append(float(np.mean(vals)))
            assert worker_means;recomputed=float(np.mean(worker_means))
        assert math.isclose(float(value),recomputed,rel_tol=1e-12,abs_tol=1e-12),(key,value,recomputed)
        sources[key]=dict(value=value,recomputed=recomputed,**provenance(folder))
    return sources

def readonly_review(folder,destination):
    """Route derived audit/export sidecars to new job, preserving all old files."""
    import formal_phase,qos_throughput
    original_save,original_export=formal_phase.save,qos_throughput.export
    try:
        formal_phase.save=lambda path,value:save(destination,value)
        qos_throughput.export=qos_throughput.derive
        receipt=formal_phase.review(folder)
    finally:formal_phase.save=original_save;qos_throughput.export=original_export
    return receipt

def run(oldjob,target_only=False):
    import fcntl
    from launch_ready import idle
    from formal_phase import geometry,source_identity,review
    from common import verify_vendor
    oldjob=Path(oldjob).resolve();oldroot=oldjob.parents[1]
    job=ROOT/'runs'/('qualification_resume_'+time.strftime('%Y%m%d_%H%M%S'));job.mkdir(parents=True)
    save(ROOT/'latest.json',dict(job=str(job),pid=os.getpid(),resumes=str(oldjob)))
    lock=Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+')
    receipts=[];completed=[]
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);idle();verify_vendor()
        static=source_identity();save(job/'source_identity.json',static)
        algorithms=verify_algorithms(oldroot);refs=read(oldjob/'isolated_reference.json')
        refs_source=verify_references(oldjob,refs,read(ROOT/'app_specs.json'))
        save(job/'reference_provenance.json',refs_source);save(job/'isolated_reference.json',refs)
        reused,remaining=technical_plan(read(ROOT/'candidate_matrix.json'))
        (job/'reaudits').mkdir()
        for c in reused:
            folder=oldjob/c['id'];accepted_old(folder,c)
            audit=readonly_review(folder,job/'reaudits'/(c['id']+'.json'))
            item=dict(case=c['id'],application=c['application'],method=c['method'],reused=True,
                      path=str(folder),summary_sha256=sha(folder/'summary.json'),case_sha256=sha(folder/'case.json'),
                      independent_review_sha256=sha(job/'reaudits'/(c['id']+'.json')),
                      raw_provenance=provenance(folder))
            receipts.append(item);completed.append(c['id'])
        save(job/'resume_identity.json',dict(oldjob=str(oldjob),algorithm_sha256=algorithms,
            unchanged_inputs=True,reused_cases=receipts,remaining_cases=[c['id'] for c in remaining],
            previous_failed_attempt=str(oldjob/'technical_xapian_OSMLplus')))
        mb=geometry()
        for index,c in enumerate(remaining):
            if any(p.exists() for p in [ROOT/'STOP_REQUESTED',job/'STOP_REQUESTED']):
                save(job/'status.json',dict(state='paused',completed=completed));return 2
            assert source_identity()==static,'Frozen sources/models changed'
            idle();c.update(mb_per_way=mb,isolated_reference=refs,ordinal=len(completed)+1,planned=15,phase='technical')
            out=job/c['id'];inp=job/(c['id']+'.input.json');save(inp,c)
            save(job/'status.json',dict(state='running',phase='targeted_OSML_lifecycle_acceptance' if index==0 else 'technical_continuation',
                                       case=c['id'],completed=len(completed),planned=15))
            with (job/(c['id']+'.worker.log')).open('w') as log:
                child=subprocess.Popen([sys.executable,str(ROOT/'launch_ready.py'),'--worker',str(inp),'--out',str(out)],stdout=log,stderr=subprocess.STDOUT)
                save(job/'current_worker.json',dict(pid=child.pid,out=str(out)))
                while child.poll() is None:
                    save(job/'heartbeat.json',dict(worker_pid=child.pid,case=c['id'],monotonic=time.monotonic()));time.sleep(15)
            if child.returncode:raise RuntimeError('Retained failed technical attempt: '+c['id'])
            review(out)
            assert source_identity()==static,'Frozen sources/models changed during technical run'
            item=dict(case=c['id'],application=c['application'],method=c['method'],reused=False,path=str(out),
                      summary_sha256=sha(out/'summary.json'),case_sha256=sha(out/'case.json'),
                      independent_review_sha256=sha(out/'formal_independent_review.json'))
            receipts.append(item);completed.append(c['id']);save(job/'completed.json',completed)
            if index==0:
                save(job/'targeted_OSML_acceptance.json',dict(passed=True,case=c['id'],path=str(out),independent_review=item))
                if target_only:
                    save(job/'status.json',dict(state='targeted_complete',completed=completed,formal_started=False));return 0
        assert len(receipts)==15
        save(job/'technical_qualification.json',dict(passed=True,hardware_verified=True,completed=completed,
            reference=refs,technical_cases=receipts,reused_runs=3,new_runs=12,source_identity=static))
        save(job/'status.json',dict(state='technical_complete',completed=15,formal_started=False));return 0
    except BaseException as exc:
        traceback.print_exc();save(job/'status.json',dict(state='failed',error=repr(exc),completed=completed,formal_started=False));return 1
    finally:lock.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--old-job',type=Path,required=True)
    parser.add_argument('--target-only',action='store_true')
    args=parser.parse_args();sys.exit(run(args.old_job,args.target_only))
