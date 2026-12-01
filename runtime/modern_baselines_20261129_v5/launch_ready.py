"""Owned calibration and modern-baseline technical qualification. No import side effects."""
import argparse,json,os,sys,time,subprocess,traceback,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'runtime_source'));sys.path.insert(0,str(ROOT))

def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,x):
    p=Path(p);t=p.with_suffix('.writing');t.write_text(json.dumps(x,indent=2,allow_nan=False)+'\n');t.replace(p)
def stamp():
    from datetime import datetime,timezone
    return datetime.now(timezone.utc).isoformat()
def idle():
    from backend import Application
    from common import command
    active={k:Application(v,'').pids() for k,v in read(ROOT/'runtime_source/applications.json').items()}
    if any(active.values()):raise RuntimeError('An existing LC workload is active: '+str(active))
    for label in ['lias.external','lias.core_control','lias.typed_pressure','lias.paper_remaining']:
        if command(['docker','ps','-aq','--filter','label='+label]).strip():raise RuntimeError('Existing owned experiment '+label)
def worker(case,out):
    from system_engine import run_case
    c=read(case);spec=read(ROOT/'runtime_source/applications.json')[c['application']]
    spec.update(cores=c['initial_cores'],ways=c['initial_ways'],threads=c['threads'])
    r=run_case(Path(out),c,spec,spec['initial_tau'],read(ROOT/'runtime_identity.json'))
    return 0 if r['status']=='passed' else 1
def be_reference(out,kind):
    from backend import Application,Resources
    from pressure import Pressure
    from perf_frames import PerfFrames
    import numpy as np
    out.mkdir();app=Application(read(ROOT/'runtime_source/applications.json')['xapian'],uuid.uuid4().hex)
    resources=Resources(app,out);p=Pressure(app.owner,out,time.monotonic());errors=[]
    try:
        resources.prepare();resources.apply(3,8,None);p.prepare();p.start(kind)
        end=time.monotonic()+35
        while time.monotonic()<end:p.check();time.sleep(.1)
        p.stop(kind)
    finally:
        try:p.capture_and_remove()
        except Exception as e:errors.append(repr(e))
        restore=resources.restore();save(out/'restoration.json',restore)
        if errors or not restore['passed']:raise RuntimeError(('reference restoration',errors,restore))
    values=[]
    for s in read(out/'pressure_perf_sessions.json'):
        if s['kind']!=kind:continue
        frames=PerfFrames(out/s['folder']/'events.txt',['cycles','instructions'],10.).poll()
        vals=[f['events']['instructions']['count']/f['events']['cycles']['count'] for f in frames
              if f['valid'] and .8<=f['interval_seconds']<=1.5 and f['events']['cycles']['count']>0]
        if len(vals)<25:raise RuntimeError('Incomplete independent BE IPC')
        values.append(float(np.mean(vals)))
    if not values:raise RuntimeError('Missing independent BE IPC')
    value=float(np.mean(values));save(out/'isolated_IPC.json',dict(value=value,kind=kind,workers=len(values),measured=True))
    return value
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--worker');ap.add_argument('--out');ap.add_argument('--reuse-reference',type=Path);args=ap.parse_args()
    if args.worker:return worker(args.worker,args.out)
    import fcntl,numpy as np
    from common import verify_vendor
    from build_candidate_matrix import main as unused
    job=ROOT/'runs'/('qualification_'+time.strftime('%Y%m%d_%H%M%S'));job.mkdir(parents=True)
    save(ROOT/'latest.json',dict(job=str(job),pid=os.getpid(),utc=stamp()))
    lock=Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+')
    completed=[]
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);idle();verify_vendor()
        size=Path('/sys/devices/system/cpu/cpu0/cache/index3/size').read_text().strip()
        mb=float(size[:-1])/(1024 if size.endswith('K') else 1)
        ways=int(Path('/sys/devices/system/cpu/cpu0/cache/index3/ways_of_associativity').read_text())
        mb_per_way=mb/ways
        refs={};specs=read(ROOT/'app_specs.json');templates=read(ROOT/'candidate_matrix.json')['cases']
        if args.reuse_reference:
            previous=read(args.reuse_reference/'isolated_reference.json')
            for key,value in previous.items():
                if not key.startswith('LC:'):continue
                _,name,q=key.split(':');old=args.reuse_reference/f'isolated_{name}_q{q}'
                ancestor=args.reuse_reference
                for _ in range(10):
                    if (old/'summary.json').exists():break
                    ancestor=Path(read(ancestor/'reference_reuse.json')['source'])
                    old=ancestor/f'isolated_{name}_q{q}'
                receipt=read(old/'summary.json');c=read(old/'case.json')
                if receipt['status']!='passed' or not read(old/'restoration.json')['passed']:raise RuntimeError('Cannot reuse unqualified reference')
                assert c['initial_cores']==6 and c['initial_ways']==12 and c['qps_trace'][0][1]==int(q)
                refs[key]=value
            save(job/'reference_reuse.json',dict(source=str(args.reuse_reference),values=refs))
        def run(c,phase):
            idle();c=dict(c,mb_per_way=mb_per_way,isolated_reference=refs,ordinal=len(completed)+1,planned=24)
            out=job/c['id'];inp=job/(c['id']+'.input.json');save(inp,c)
            save(job/'status.json',dict(state='running',phase=phase,case=c['id'],completed=len(completed),utc=stamp()))
            with (job/(c['id']+'.worker.log')).open('w') as log:
                child=subprocess.Popen([sys.executable,str(ROOT/'launch_ready.py'),'--worker',str(inp),'--out',str(out)],stdout=log,stderr=subprocess.STDOUT)
                save(job/'current_worker.json',dict(pid=child.pid,out=str(out)))
                while child.poll() is None:
                    save(job/'heartbeat.json',dict(utc=stamp(),worker_pid=child.pid,case=c['id']));time.sleep(15)
            r=read(out/'summary.json')
            if child.returncode or r['status']!='passed':raise RuntimeError(('Retained technical failure',c['id'],r.get('failure')))
            if not read(out/'restoration.json')['passed']:raise RuntimeError('Restoration failed')
            completed.append(c['id']);save(job/'completed.json',completed)
            return out,r
        for name,spec in specs.items():
            for q in sorted(set([spec['low_qps'],spec['high_qps']])):
                if f'LC:{name}:{q}' in refs:continue
                c=dict(next(r for r in templates if r['application']==name))
                c.update(id=f'isolated_{name}_q{q}',method='reference',seed=7751,initial_cores=6,initial_ways=12,
                         precondition_seconds=20,measurement_seconds=30,expected_measurement_requests=30*q,
                         qps_trace=[[0,q]],pressure_events=[])
                out,r=run(c,'independent_LC_reference')
                samples=[json.loads(l) for l in (out/'modern_telemetry.jsonl').read_text().splitlines()]
                values=[s['lc_ipc'] for s in samples if s['observed_seconds']>=r['measurement_origin_seconds']]
                if len(values)<20:raise RuntimeError('Insufficient LC reference observations')
                refs[f'LC:{name}:{q}']=float(np.mean(values));save(job/'isolated_reference.json',refs)
        for kind in ['cpu','cache','memory']:
            idle();save(job/'status.json',dict(state='running',phase='independent_BE_reference',case=kind,utc=stamp()))
            refs['BE:'+kind]=be_reference(job/('isolated_BE_'+kind),kind);save(job/'isolated_reference.json',refs)
        for name in specs:
            for method in ['Lias','PARTIES','CLITE','OSML+','Orchid']:
                c=dict(next(r for r in templates if r['application']==name and r['method']==method and r['scenario']=='qps_external'))
                c.update(id=f'technical_{name}_{method.replace("+","plus")}',seed=7751)
                out,r=run(c,'technical')
                from qos_throughput import export
                save(out/'qos_throughput_acceptance.json',export(out))
        save(job/'technical_qualification.json',dict(passed=True,completed=completed,reference=refs,hardware_verified=True,utc=stamp()))
        save(job/'status.json',dict(state='technical_complete',formal_started=False,completed=len(completed),utc=stamp()))
        return 0
    except BaseException as e:
        traceback.print_exc();save(job/'status.json',dict(state='failed',error=repr(e),completed=completed,utc=stamp()));return 1
    finally:lock.close()
if __name__=='__main__':sys.exit(main())
