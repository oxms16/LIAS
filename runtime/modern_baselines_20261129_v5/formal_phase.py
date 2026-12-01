"""Queue first-seed45 only after this exact qualification passes and exits.

No import side effects. Failures stop; no automatic retries or parameter changes.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'runtime_source'));sys.path.insert(0,str(ROOT))

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,value):
    path=Path(path);temp=path.with_suffix('.writing')
    temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temp.replace(path)

def source_identity(root=ROOT):
    result={}
    for path in root.rglob('*'):
        parts=path.relative_to(root).parts
        if any(p in ('runs','__pycache__','.git','.venv_tf','reader_dependencies') for p in parts):continue
        if path.is_file() and (path.suffix in ('.py','.npz','.joblib') or
            parts[0] in ('runtime_source','osml_plus_models') and path.suffix=='.json' or
            path.name in ('candidate_matrix.json','app_specs.json','runtime_identity.json','vendor_identity.json','applications.json')):
            result[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    return result

def formal_cases(payload):
    rows=[dict(r) for r in payload['cases'] if r['seed']==7601]
    methods={'Lias','PARTIES','CLITE','OSML+','Orchid'}
    assert len(rows)==45 and len({r['id'] for r in rows})==45
    assert {r['method'] for r in rows}==methods
    assert len({r['application'] for r in rows})==3 and len({r['scenario'] for r in rows})==3
    for i,row in enumerate(rows):row.update(ordinal=i+1,planned=45)
    return rows

def eligibility(job,parent_alive):
    status=read(job/'status.json') if (job/'status.json').exists() else {}
    if status.get('state')=='failed':return 'failed'
    receipt=read(job/'technical_qualification.json') if (job/'technical_qualification.json').exists() else {}
    if receipt.get('passed') is not True or receipt.get('hardware_verified') is not True:return 'waiting'
    if not (job/'isolated_reference.json').exists():return 'failed'
    refs=read(job/'isolated_reference.json')
    if not refs or refs!=receipt.get('reference'):return 'failed'
    if status.get('state')!='technical_complete' or parent_alive:return 'waiting'
    return 'ready'

def alive(pid):
    path=Path('/proc')/str(pid)/'stat'
    try:return path.read_text().split(')')[-1].split()[0]!='Z'
    except FileNotFoundError:return False

def geometry():
    path=Path('/sys/devices/system/cpu/cpu0/cache/index3')
    size=(path/'size').read_text().strip();ways=int((path/'ways_of_associativity').read_text())
    scale={'K':1/1024,'M':1.,'G':1024.}
    return float(size[:-1])*scale[size[-1]]/ways

def review(folder):
    """Independent raw latency/perf, original RF and actual baseline input replay."""
    import joblib,numpy as np
    from perf_frames import PerfFrames
    result=read(folder/'summary.json');case=read(folder/'case.json')
    restore=read(folder/'restoration.json')
    assert result['status']=='passed' and restore['passed'] is True and not restore.get('cleanup_errors')
    rows=np.fromfile(folder/'captured/lats.bin',dtype=np.uint64).reshape(-1,3)
    measured=rows[case['precondition_seconds']*case['qps_trace'][0][1]:]
    assert len(rows)==result['requests'] and len(measured)==result['measurement_requests']
    assert abs(len(measured)-case['expected_measurement_requests'])<=9
    assert abs(float(np.percentile(measured[:,2],99))/1e6-result['pooled_p99_ms'])<1e-9
    recorded=[json.loads(line) for line in (folder/'frames.jsonl').read_text().splitlines() if line.strip()]
    raw_count=0
    for segment in read(folder/'sessions.json'):
        raw=PerfFrames(folder/segment['folder']/'events.txt',segment['events'],10.).poll()
        selected=[r for r in recorded if r['segment']==segment['segment']]
        assert len(raw)==len(selected)
        for a,b in zip(raw,selected):assert a['perf_seconds']==b['perf_seconds'] and a['events']==b['events']
        raw_count+=len(raw)
    predictions=read(folder/'RF_results.json')
    if predictions:
        model=joblib.load(ROOT/'runtime_source/models'/case['application']/'RF_candidate.joblib')
        for row in predictions:
            x=np.array([row['input_vector']]);assert int(model.predict(x)[0])==row['prediction']
            assert np.allclose(model.predict_proba(x)[0],row['probabilities'],rtol=1e-12,atol=1e-12)
    replay_count=0
    if case['method'] in ('OSML+','Orchid'):
        from modern_policy import ModernPolicy
        policy=ModernPolicy(case['method'],case['seed'],case['mb_per_way'])
        for row in read(folder/'modern_decisions.json'):
            output=policy.observe(row['input']);expected=row['decision']
            assert (output['target_cores'],output['target_ways'])==(expected['target_cores'],expected['target_ways'])
            replay_count+=1
        assert replay_count>0
    elif case['method'] in ('PARTIES','CLITE'):
        from baseline_policy import Baseline
        policy=Baseline(case['method'],case['seed']);cores,ways=3,8
        reports={r['id']:r for r in read(folder/'reports.json')}
        for row in read(folder/'decisions.json'):
            feedback=reports[row['report_id']]['p99_ms'];assert feedback==row['feedback']
            output=policy.observe(feedback,cores,ways)
            assert (output['target_cores'],output['target_ways'])==(row['target_cores'],row['target_ways'])
            cores,ways=output['target_cores'],output['target_ways'];replay_count+=1
    events=read(folder/'driver_events.json');assert len(events)==len(case['events'])
    for event in events:
        if event['kind']=='pressure_stop':
            state=read(folder/('pressure_'+event['pressure']+'_before_stop.json'))['State']
            assert state['Running'] and not state['OOMKilled']
    from qos_throughput import export
    metrics=export(folder);assert metrics['passed'] is True
    receipt=dict(passed=True,requests=len(rows),measurement_requests=len(measured),
                 raw_perf_frames=raw_count,original_RF_predictions=len(predictions),baseline_replay_steps=replay_count,
                 qos_throughput=metrics)
    save(folder/'formal_independent_review.json',receipt)
    return receipt

def run(qualification,parent_pid,wait_hours=12):
    import fcntl
    from launch_ready import idle
    from common import verify_vendor
    qualification=Path(qualification).resolve()
    assert qualification.parent==ROOT/'runs','Qualification must belong to this exact source deployment'
    job=ROOT/'runs'/('formal45_'+time.strftime('%Y%m%d_%H%M%S'));job.mkdir()
    save(ROOT/'latest_formal.json',dict(job=str(job),qualification=str(qualification),pid=os.getpid()))
    identity=source_identity();save(job/'source_identity.json',identity)
    deadline=time.monotonic()+wait_hours*3600;wait=threading.Event();completed=[];started_count=0
    def pause():return any(p.exists() for p in [ROOT/'STOP_REQUESTED',job/'STOP_REQUESTED',qualification/'STOP_REQUESTED'])
    lock=None
    try:
        while True:
            if pause():save(job/'status.json',dict(state='paused',completed=completed));return 2
            assert source_identity()==identity,'Source/model identity changed while waiting'
            state=eligibility(qualification,alive(parent_pid))
            if state=='failed':raise RuntimeError('Exact technical prerequisite failed; formal not started')
            if state=='ready':break
            if time.monotonic()>deadline:raise TimeoutError('Bounded qualification wait expired')
            save(job/'status.json',dict(state='waiting_for_exact_qualification',qualification=str(qualification),parent_pid=parent_pid))
            wait.wait(60)
        lock=Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);idle();verify_vendor()
        receipt=read(qualification/'technical_qualification.json')
        manifest=receipt.get('technical_cases')
        if manifest:
            assert len(manifest)==15 and len({(x['application'],x['method']) for x in manifest})==15
            assert {(x['application'],x['method']) for x in manifest}=={(a,m) for a in ['xapian','moses','img-dnn'] for m in ['Lias','PARTIES','CLITE','OSML+','Orchid']}
            from resume_qualification import readonly_review
            audits={};audit_folder=job/'qualification_audits';audit_folder.mkdir()
            for item in manifest:
                folder=Path(item['path'])
                assert hashlib.sha256((folder/'summary.json').read_bytes()).hexdigest()==item['summary_sha256']
                assert hashlib.sha256((folder/'case.json').read_bytes()).hexdigest()==item['case_sha256']
                audits[item['case']]=readonly_review(folder,audit_folder/(item['case']+'.json'))
        else:
            technical_folders=[p.parent for p in qualification.glob('technical_*/summary.json')]
            assert len(technical_folders)==15,'All15 technical cases required before independent audit'
            audits={p.name:review(p) for p in technical_folders}
        save(job/'qualification_reaudit.json',dict(passed=True,cases=audits))
        refs=read(qualification/'isolated_reference.json');mb_per_way=geometry()
        cases=formal_cases(read(ROOT/'candidate_matrix.json'))
        required={'BE:'+kind for c in cases for kind in [e['kind'] for e in c['pressure_events']]}
        required.update(f'LC:{c["application"]}:{q}' for c in cases for _,q in c['qps_trace'])
        assert required<=refs.keys() and all(float(refs[k])>0 for k in required),'Missing independent matching IPC references'
        save(job/'prerequisite_receipt.json',dict(qualification=str(qualification),
            receipt=read(qualification/'technical_qualification.json'),reference=refs,mb_per_way=mb_per_way))
        for case in cases:
            if pause():save(job/'status.json',dict(state='paused',completed=completed));return 2
            assert source_identity()==identity,'Frozen sources/models changed'
            idle();case.update(mb_per_way=mb_per_way,isolated_reference=refs,phase='formal')
            out=job/case['id'];inp=job/(case['id']+'.input.json');save(inp,case)
            save(job/'status.json',dict(state='running',case=case['id'],completed=len(completed),planned=45))
            with (job/(case['id']+'.worker.log')).open('w') as log:
                started_count+=1
                child=subprocess.Popen([sys.executable,str(ROOT/'launch_ready.py'),'--worker',str(inp),'--out',str(out)],stdout=log,stderr=subprocess.STDOUT)
                save(job/'current_worker.json',dict(pid=child.pid,case=case['id'],out=str(out)))
                while child.poll() is None:
                    save(job/'heartbeat.json',dict(worker_pid=child.pid,case=case['id'],monotonic=time.monotonic()))
                    wait.wait(15)
            if child.returncode:raise RuntimeError('Retained failed formal case: '+case['id'])
            review(out);assert source_identity()==identity,'Frozen sources/models changed during case'
            completed.append(case['id']);save(job/'completed.json',completed)
        save(job/'status.json',dict(state='complete',completed=45,planned=45))
        save(job/'formal_completion.json',dict(complete=True,runs=completed,qualification=str(qualification)))
        return 0
    except BaseException as exc:
        traceback.print_exc();save(job/'status.json',dict(state='failed',error=repr(exc),completed=completed,formal_started=started_count>0,started_runs=started_count))
        return 1
    finally:
        if lock:lock.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--qualification','--qualification-job',dest='qualification',required=True)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--parent-pid',type=int,required=True);parser.add_argument('--wait-hours',type=float,default=12)
    args=parser.parse_args()
    if args.root.resolve()!=ROOT.resolve():parser.error('--root must match this exact deployed source folder')
    sys.exit(run(args.qualification,args.parent_pid,args.wait_hours))
