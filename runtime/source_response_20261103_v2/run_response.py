"""Fixed-resource source-injection acquisition; no scheduling actions."""
import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import math
import random
import re
import signal
import subprocess
import time
import uuid
from pathlib import Path
import numpy as np
from metrics import SourceSignals
from perf_frames import PerfFrames
from perf_lifecycle import stop_perf

HERE = Path(__file__).resolve().parent
BASE_SHA = '5c3445df70a3fce5accd848625f2d66546cde94b24c52491086b402867be8576'
FROZEN = ['protocol.json', 'metrics.py', 'perf_frames.py', 'collector_base.py',
          'run_response.py', 'freeze_threshold.py', 'perf_lifecycle.py']


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path, value): Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n')
def identities(): return {name: sha(HERE/name) for name in FROZEN}


def load_base():
    if sha(HERE/'collector_base.py') != BASE_SHA: raise ValueError('Unexpected collector source')
    spec = importlib.util.spec_from_file_location('base', HERE/'collector_base.py')
    base = importlib.util.module_from_spec(spec); spec.loader.exec_module(base)
    base.stop_perf = stop_perf  # Keep the original base bytes frozen; replace only scoped termination.
    return base


def stress_state(base, name):
    return json.loads(base.command(['docker','inspect',name]))[0]


class Injection:
    def __init__(self, base, p, case, root, out):
        self.base, self.p, self.case, self.out = base, p, case, out
        self.owner = root.name+'-'+uuid.uuid4().hex[:12]
        self.name = 'lias-src-'+uuid.uuid4().hex[:16]
        self.created = self.started = False
        self.ready = self.last_check = None
        self.spec = p['stressors'][case['external']]

    def start(self, elapsed):
        cpus = self.spec['cpuset']
        args = ['docker','create','--pull','never','--name',self.name,
                '--label','lias.source_response='+self.owner,'--network','none',
                '--cpuset-cpus',cpus,'--cpuset-mems','0','--memory','2g','--memory-swap','2g',
                '--pids-limit','64',self.p['stress_image']]+self.spec['arguments']+[
                '--no-rand-seed','--timeout',str(self.p['deadline_seconds']+30)+'s','--metrics-brief']
        save(self.out/'stress_launch.json', {'command':args, 'start_request_seconds':elapsed(),
                                           'label':self.owner, 'name':self.name})
        self.base.command(args); self.created = True
        self.base.command(['docker','start',self.name]); self.started = True
        deadline = time.monotonic()+8
        worker = {'cpu':'stress-ng-cpu','cache':'stress-ng-cache','memory':'stress-ng-vm'}[self.case['external']]
        while time.monotonic() < deadline:
            info = stress_state(self.base, self.name)
            top = self.base.command(['docker','top',self.name,'-eo','pid,comm']) if info['State']['Running'] else ''
            if worker in top:
                self.ready = elapsed(); self.last_check = time.monotonic()
                save(self.out/'stress_ready.json', {'seconds':self.ready, 'top':top, 'inspect':info,
                                                   'scope':'Observed running worker, not exact pressure onset acknowledgement'})
                return
            if not info['State']['Running']: raise RuntimeError('Injection exited before a worker was observed')
            time.sleep(.1)
        raise TimeoutError('No live injection worker within startup deadline')

    def check_alive(self):
        if self.started and time.monotonic()-self.last_check >= 1:
            info = stress_state(self.base,self.name)
            if not info['State']['Running'] or info['State']['OOMKilled']:
                raise RuntimeError('Injection ended or was OOM-killed before application exit')
            self.last_check = time.monotonic()

    def cleanup(self):
        if not self.created: return {'restored':True, 'started':False}
        info = stress_state(self.base,self.name)
        if info['Config']['Labels'].get('lias.source_response') != self.owner:
            raise RuntimeError('Refuse to stop a container without matching ownership label')
        save(self.out/'stress_before_stop.json', info)
        if info['State']['Running']: self.base.command(['docker','stop','--time','5',self.name])
        after = stress_state(self.base,self.name)
        # docker logs normally writes stderr. Preserve both streams.
        logs = subprocess.run(['docker','logs',self.name],text=True,capture_output=True,check=True)
        (self.out/'stress.log').write_text(logs.stdout+logs.stderr)
        save(self.out/'stress_after_stop.json', after)
        self.base.command(['docker','rm',self.name])
        remaining = self.base.command(['docker','ps','-aq','--filter','label=lias.source_response='+self.owner]).strip()
        return {'restored':not remaining, 'started':self.started, 'oom_killed':after['State']['OOMKilled'],
                'exit_code_after_our_stop':after['State']['ExitCode'], 'ready_seconds':self.ready}


def run_case(base, root, case, p, tau, original, cat_original, mapping, backup):
    out=root/case['id']; out.mkdir(); (out/'captured').mkdir()
    save(out/'case.json',case)
    if base.app_pids('xapian') or base.snapshot('xapian') != original or base.command(['sudo','-n','pqos','--iface=os','-s']) != cat_original:
        raise RuntimeError('Original application/resources are busy or have changed')
    metric=SourceSignals(p,tau); reports=[]; frames=[]; errors=[]; failure=None
    app=perf=pid=None; roi=high=ended=perf_start=None; baseline_time=ucl_time=None
    stage='setup'; failure_detail=None
    start=time.monotonic(); elapsed=lambda: time.monotonic()-start
    injection=Injection(base,p,case,root,out); inject_result={'restored':True,'started':False}
    expected=p['low_qps']*p['low_seconds']+case['high_qps']*p['high_seconds']
    events=list(dict.fromkeys(p['eie_features']+p['iie_features']+p['auxiliary_events']))
    save(out/'budget.json', {'expected_requests':expected,'tau':tau})
    def set_qps(qps):
        base.command(['docker','exec','xapian','sh','-c','printf "%s\\n" "$1" > "$2"','sh',str(qps),base.APP+'/RPS_NOW'])
    def consume(reader, handle):
        nonlocal baseline_time,ucl_time
        for frame in reader.poll():
            frame['observed_seconds']=elapsed()
            frame['end_seconds']=perf_start-start+frame['perf_seconds']
            frame['eligible_roi']=roi is not None and frame['end_seconds'] >= roi+1
            if frame['eligible_roi']:
                result=metric.update(frame['rates'] if frame['valid'] else None)
                frame['signals']=result
                if result['state']=='baseline_ready': baseline_time=frame['end_seconds']
                if result['state']=='observed' and result['eie']['signed']['ready'] and ucl_time is None:
                    ucl_time=frame['end_seconds']
            frames.append(frame); handle.write(json.dumps(frame)+'\n'); handle.flush()
    try:
        base.command(['sudo','-n','pqos','--iface=os','-a','llc:1=0-9'])
        active_cat=base.command(['sudo','-n','pqos','--iface=os','-s'])
        (out/'cat_active.txt').write_text(active_cat)
        if any(not re.search(rf'Core {cpu},[^\n]*=> COS1\b',active_cat) for cpu in range(10)) or 'L3CA COS1 => MASK 0xff000' not in active_cat:
            raise RuntimeError('Unexpected shared8-way LLC configuration')
        set_qps(p['low_qps'])
        env={'TBENCH_QPS':p['low_qps'],'TBENCH_MAXREQS':expected,'TBENCH_WARMUPREQS':p['low_qps']*p['warmup_seconds'],
             'TBENCH_MINSLEEPNS':100000,'TBENCH_RANDSEED':case['seed'],'TBENCH_TERMS_FILE':p['input_root']+'/terms.in'}
        launch=['docker','exec','--workdir',base.APP]
        for key,value in env.items(): launch+=['--env',f'{key}={value}']
        launch+=['xapian',base.APP+'/xapian_integrated','-n',str(p['threads']),'-d',p['input_root']+'/wiki','-r','1000000000']
        save(out/'launch.json',launch)
        with (out/'application.log').open('w') as al,(out/'perf_launcher.log').open('w') as pl,(out/'reports.jsonl').open('w') as rl,(out/'frames.jsonl').open('w') as fl:
            app=subprocess.Popen(launch,stdout=al,stderr=subprocess.STDOUT)
            while elapsed()<10:
                candidates=base.app_pids('xapian')
                if len(candidates)==1: pid=candidates[0]; break
                if app.poll() is not None: raise RuntimeError('Application exited during startup')
                time.sleep(.15)
            if pid is None: raise RuntimeError('No unique Xapian PID')
            perf_start=time.monotonic()
            perf=subprocess.Popen(['sudo','-n','sh','-c','printf "%s\\n" "$$" > "$1"; shift; exec "$@"','sh',str(out/'perf.pid'),
                                   'perf','stat','-I','1000','-x',';','-e',','.join(events),'-p',str(pid),'-o',str(out/'events.txt')],stdout=pl,stderr=subprocess.STDOUT)
            reader=PerfFrames(out/'events.txt',events,p['minimum_counter_runtime_percent'])
            last=(backup/'latency_of_last_second.txt').read_text()
            stage='monitoring'
            while app.poll() is None:
                if elapsed()>p['deadline_seconds']: raise TimeoutError('Predeclared per-run deadline exceeded')
                payload=base.command(['docker','exec','xapian','cat',base.APP+'/latency_of_last_second.txt'])
                if payload!=last:
                    entry={'observed_seconds':elapsed(),'payload':payload}
                    try:
                        entry.update(base.parse_report(payload)); reports.append(entry)
                        if roi is None: roi=elapsed()
                    except ValueError as exc: entry['parse_error']=str(exc)
                    rl.write(json.dumps(entry)+'\n'); rl.flush(); last=payload
                consume(reader,fl)
                if roi is not None:
                    if high is None and elapsed()-roi >= p['low_seconds']:
                        set_qps(case['high_qps']); high=elapsed()
                        save(out/'qps_write.json', {'seconds':high,'requested_qps':case['high_qps'],
                                                   'qps_increase':case['high_qps']>p['low_qps'],'exact_acknowledgement':False})
                    if injection.spec and not injection.started and elapsed()-roi >= p['low_seconds']+case['external_offset_seconds']:
                        injection.start(elapsed)
                injection.check_alive()
                time.sleep(.15)
            ended=elapsed();stage='stop_perf';base.stop_perf(perf,out);consume(reader,fl)
            stage='validate_application_exit'
            if app.returncode!=0: raise RuntimeError('Nonzero application exit')
            stage='validate_injection_lifetime'
            if injection.started:
                info=stress_state(base,injection.name)
                if not info['State']['Running'] or info['State']['OOMKilled']: raise RuntimeError('Injection did not remain running until application exit')
    except BaseException as exc:
        failure=type(exc).__name__+': '+str(exc)
        failure_detail={'stage':stage,'type':type(exc).__name__,
                        'stderr':getattr(exc,'stderr',None),'command_returncode':getattr(exc,'returncode',None)}
    finally:
        # End external pressure before cleanup of a failed/incomplete LC run.
        try: inject_result=injection.cleanup()
        except BaseException as exc: errors.append('injection_cleanup:'+str(exc))
        try:
            if pid is not None and pid in base.app_pids('xapian'):
                base.command(['sudo','-n','kill','-TERM',str(pid)])
                try: app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if pid in base.app_pids('xapian'): base.command(['sudo','-n','kill','-KILL',str(pid)])
                    app.wait(timeout=5)
        except BaseException as exc: errors.append('application_cleanup:'+str(exc))
        try: base.stop_perf(perf,out)
        except BaseException as exc: errors.append('perf_cleanup:'+str(exc))
        for name in base.FILES:
            try: base.command(['docker','cp','xapian:'+base.APP+'/'+name,str(out/'captured'/name)])
            except BaseException as exc: errors.append('capture:'+name+':'+str(exc))
        for cos in sorted(set(mapping.values())):
            cpus=','.join(str(cpu) for cpu,value in mapping.items() if value==cos)
            try: base.command(['sudo','-n','pqos','--iface=os','-a',f'llc:{cos}={cpus}'])
            except BaseException as exc: errors.append('cat_restore:'+str(exc))
        for name in base.FILES:
            try: base.command(['docker','cp',str(backup/name),'xapian:'+base.APP+'/'+name])
            except BaseException as exc: errors.append('file_restore:'+str(exc))
    resource_ok=not errors and inject_result['restored'] and base.snapshot('xapian')==original and not base.app_pids('xapian') and base.command(['sudo','-n','pqos','--iface=os','-s'])==cat_original
    file_checks={name:base.command(['docker','exec','xapian','sha256sum',base.APP+'/'+name]).split()[0]==sha(backup/name) for name in base.FILES}
    resource_ok=resource_ok and all(file_checks.values())
    raw_path=out/'captured/lats.bin'; values=np.zeros((0,3)); fresh=False
    if raw_path.exists():
        raw=np.fromfile(raw_path,dtype=np.uint64); fresh=sha(raw_path)!=sha(backup/'lats.bin')
        if fresh and raw.size>0 and raw.size%3==0: values=raw.reshape(-1,3)/1e6
    exit_s=ended if ended is not None else elapsed()
    active=[f for f in frames if f['eligible_roi'] and f['end_seconds'] <= exit_s-.5]
    valid=[f for f in active if f['valid']]
    expected_slots=max(1,math.floor(exit_s-.5-(roi+1))) if roi is not None else 1
    coverage=min(1.,len(valid)/expected_slots)
    high_reports=[r for r in reports if high is not None and r['observed_seconds'] >= high+p['phase_guard_seconds']]
    high_frames=[f for f in valid if high is not None and f['end_seconds']>=high+p['phase_guard_seconds'] and f.get('signals',{}).get('state')=='observed']
    event_times=[high] if high is not None else []
    if injection.ready is not None: event_times.append(injection.ready)
    checks={'normal_application_exit':app is not None and app.returncode==0,
            'driver_completed_without_error':failure is None,
            'fresh_three_column_binary':fresh and len(values)>0,
            'count_within_preregistered_boundary':abs(len(values)-expected)<=p['threads']-1,
            'counter_time_coverage':coverage>=p['minimum_valid_frame_fraction'],
            'baseline_and_ucl_before_events':bool(event_times) and baseline_time is not None and ucl_time is not None and ucl_time<min(event_times),
            'enough_high_reports':len(high_reports)>=max(3,p['high_seconds']//2),
            'planned_injection_observed':case['external']=='none' or injection.ready is not None,
            'injection_not_oom':not inject_result.get('oom_killed',False),
            'resource_restoration':resource_ok,'perf_normal_stop':perf is not None and perf.returncode in(0,130,-2)}
    result={'case':case,'status':'passed' if all(checks.values()) else 'failed','checks':checks,'failure':failure,'cleanup_errors':errors,
            'failure_detail':failure_detail,'application_returncode':app.returncode if app else None,
            'perf_returncode':perf.returncode if perf else None,
            'expected_requests':expected,'recorded_requests':len(values),'exact_count_matches':len(values)==expected,
            'latency_sha256':sha(raw_path) if raw_path.exists() else None,'roi_seconds':roi,'high_write_seconds':high,
            'external_ready_seconds':injection.ready,'exit_seconds':exit_s,'injection_cleanup':inject_result,
            'baseline':metric.baseline,'floored_features':[f for f in metric.features if metric.baseline and metric.baseline[f]<p['baseline_floor_native_units_per_second']],
            'baseline_seconds':baseline_time,'ucl_ready_seconds':ucl_time,'valid_counter_frames':len(valid),'expected_counter_slots':expected_slots,'counter_time_coverage':coverage,
            'high_report_count':len(high_reports),'high_iie_values':[f['signals']['iie'] for f in high_frames],
            'pooled_p99_ms':float(np.percentile(values[:,2],99)) if len(values) else None,
            'pooled_queue_p99_ms':float(np.percentile(values[:,0],99)) if len(values) else None,
            'pooled_service_p99_ms':float(np.percentile(values[:,1],99)) if len(values) else None}
    for target in p['reference_qos_ms']:
        result[f'high_violation_ratio_{target}ms']=sum(r['p99_ms']>target for r in high_reports)/len(high_reports) if high_reports else None
    save(out/'summary.json',result)
    print(json.dumps({'case':case['id'],'status':result['status'],'failure':failure,'failed_checks':[k for k,v in checks.items() if not v],
                      'floored':result['floored_features'],'p99_ms':result['pooled_p99_ms'],'restored':resource_ok}),flush=True)
    return result


def cases_for(p,phase):
    if phase=='preflight':
        return [{'id':'short_'+ext,'seed':91+i,'external':ext,'external_offset_seconds':0,'high_qps':900} for i,ext in enumerate(p['stressors'])]
    if phase=='calibration':
        cases=[{'id':f'cal_q{q}_s{s}','seed':s,'external':'none','external_offset_seconds':0,'high_qps':q} for q in p['calibration_qps'] for s in p['calibration_seeds']]
        random.Random(p['order_seed']).shuffle(cases); return cases
    cases=[]; rng=random.Random(p['order_seed']+1)
    for i,seed in enumerate(p['evaluation_seeds']):
        group=[{'id':f'eval_s{seed}_q{q}_{ext}','seed':seed,'external':ext,'high_qps':q,
                'external_offset_seconds':p['external_offsets_seconds'][i]} for q in[p['low_qps'],p['evaluation_high_qps']] for ext in p['stressors']]
        rng.shuffle(group); cases+=group
    return cases


def main(args):
    p=json.loads((HERE/'protocol.json').read_text()); tau=None; frozen=identities(); base=load_base()
    if args.phase=='preflight':
        p.update({'baseline_frames':5,'ucl_window':6,'low_seconds':18,'high_seconds':10,'warmup_seconds':3,'deadline_seconds':90})
    if args.phase=='evaluation':
        artifact=json.loads(args.tau.read_text())
        if artifact['source_identities']!=frozen: raise ValueError('Source changed since independent calibration')
        tau=artifact['tau']
    cases=cases_for(p,args.phase)
    if args.cases_file is not None:
        if args.phase!='evaluation': raise ValueError('Explicit continuation cases require evaluation phase')
        subset=json.loads(args.cases_file.read_text())
        canonical={c['id']:c for c in cases}
        if len({c['id'] for c in subset})!=len(subset) or any(canonical.get(c['id'])!=c for c in subset):
            raise ValueError('Continuation cases differ from frozen design')
        cases=subset
    if args.preflight_only is not None:
        if args.phase!='preflight': raise ValueError('Short-check filter requires preflight')
        cases=[c for c in cases if c['external']==args.preflight_only]
    p.update({'phase':args.phase,'cases':cases,'tau':tau})
    root=args.out.resolve(); root.mkdir(parents=True,exist_ok=False); save(root/'protocol.json',p)
    with contextlib.ExitStack() as stack:
        for path in [HERE.parent/'xapian_experiment.lock',HERE/'xapian_source_response.lock',
                     HERE.parent/'iie_loop_20261102/xapian_iie.lock',HERE.parent/'cpu_scaling_20261102/xapian_cpu_scaling.lock',
                     HERE.parent/'load_calibration_20261031/xapian_calibration.lock']:
            lock=stack.enter_context(path.open('a')); fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        original=base.snapshot('xapian'); cat_original=base.command(['sudo','-n','pqos','--iface=os','-s'])
        if original['cpuset']!=p['cpuset'] or original['memory_limit']!=17179869184 or original['cpu_quota']!=0 or base.app_pids('xapian'):
            raise RuntimeError('Unexpected or busy original Xapian state')
        if base.command(['docker','inspect','--format','{{.HostConfig.CpusetMems}}','xapian']).strip()!='0': raise RuntimeError('Unexpected Xapian NUMA binding')
        if base.command(['docker','inspect','--format','{{.Id}}',p['stress_image']]).strip()!=p['stress_image']: raise RuntimeError('Unexpected pressure image')
        mapping={int(cpu):int(cos) for cpu,cos in re.findall(r'Core (\d+),[^\n]*=> COS(\d+)',cat_original) if int(cpu)<10}
        if len(mapping)!=10: raise RuntimeError('Incomplete original CAT core mapping')
        (root/'cat_original.txt').write_text(cat_original)
        backup=root/'original_app_files'; backup.mkdir()
        for name in base.FILES: base.command(['docker','cp','xapian:'+base.APP+'/'+name,str(backup/name)])
        save(root/'manifest.json',{'source_identities':frozen,'original_snapshot':original,'tau_sha256':sha(args.tau) if args.tau else None})
        (root/'processes_before.txt').write_text(base.command(['ps','-eo','pid,comm,pcpu,pmem,args']))
        completed=[]; save(root/'progress.json',{'completed':0,'planned':len(cases),'running':None})
        try:
            for case in cases:
                save(root/'progress.json',{'completed':len(completed),'planned':len(cases),'running':case['id']})
                result=run_case(base,root,case,p,tau,original,cat_original,mapping,backup)
                completed.append(result)
                if result['status']!='passed': raise RuntimeError('Technical quality failure; preserve result and stop without automatic retry')
        finally:
            final={'completed':len(completed),'planned':len(cases),'passed':sum(r['status']=='passed' for r in completed),
                   'all_passed':len(completed)==len(cases) and all(r['status']=='passed' for r in completed)}
            save(root/'batch_summary.json',final); save(root/'progress.json',{**final,'running':None})


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--phase',choices=['preflight','calibration','evaluation'],required=True)
    parser.add_argument('--tau',type=Path);parser.add_argument('--cases-file',type=Path)
    parser.add_argument('--preflight-only',choices=['none','cpu','cache','memory'])
    parser.add_argument('--execute',action='store_true'); args=parser.parse_args()
    if not args.execute: parser.error('--execute required')
    if args.phase=='evaluation' and args.tau is None: parser.error('Frozen tau required')
    def stop(signum,frame): raise KeyboardInterrupt('Termination requested; restoring owned resources')
    signal.signal(signal.SIGTERM,stop)
    main(args)
