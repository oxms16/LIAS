"""Owned16-core topology/capacity probe, no RF/controller or formal evaluation."""
import ctypes,json,math,os,pwd,re,signal,struct,subprocess,time
from pathlib import Path
from task_cpu import TaskCPU
from native_perf import Session
from live import Live
BASE=Path(__file__).resolve().parent;ROOT=Path('/sys/fs/resctrl');CG=Path('/sys/fs/cgroup')
ASSET=BASE.parent/'lias_amd_portability_20261205'
def read(p):return json.loads(p.read_text())
def save(p,v):
    t=p.with_suffix('.tmp');t.write_text(json.dumps(v,indent=2)+'\n');t.replace(p)
def proc(group):return [int(x) for x in (group/'cgroup.procs').read_text().split()]
def cpuuse(group):return int(dict(line.split() for line in (group/'cpu.stat').read_text().splitlines())['usage_usec'])/1e6
def cpulist(cpus):return ','.join(map(str,sorted(cpus)))
def partition(domains,n):
    lc=[];be=[]
    for i,cpus in enumerate(domains.values()):
        take=2+(i<(n-8))
        lc+=cpus[:take];be+=cpus[take:]
    assert len(lc)==n and len(be)==16-n and not set(lc)&set(be)
    return lc,be
def schemata(group,domains,mask):
    lines=[]
    for line in (group/'schemata').read_text().splitlines():
        key,values=line.split(':',1)
        if key.strip()=='L3':values=';'.join(k+'='+('%04x'%mask if k in domains else v) for entry in values.strip().split(';') for k,v in [entry.split('=')])
        lines.append(key+':'+values)
    (group/'schemata').write_text('\n'.join(lines)+'\n')
    actual=(group/'schemata').read_text()
    for domain in domains:assert re.search(r'(?:L3:|;)'+domain+r'=%04x(?:;|\s|$)'%mask,actual)
    return actual
def kill_owned(group,uid):
    for sig in (signal.SIGTERM,signal.SIGKILL):
        for pid in proc(group):
            try:
                assert Path('/proc',str(pid)).stat().st_uid==uid
                os.kill(pid,sig)
            except (FileNotFoundError,ProcessLookupError):pass
        limit=time.monotonic()+3
        while proc(group) and time.monotonic()<limit:time.sleep(.05)
def thread_snapshot(pid,tids):
    result={}
    for tid in tids:
        path=Path('/proc',str(pid),'task',str(tid))
        try:
            fields=(path/'schedstat').read_text().split()
            result[str(tid)]=dict(runtime_ns=int(fields[0]),runqueue_wait_ns=int(fields[1]),
                timeslices=int(fields[2]),wchan=(path/'wchan').read_text().strip())
        except (FileNotFoundError,ProcessLookupError):
            pass
    return result

def main():
    assert os.geteuid()==0
    for name,digest in read(BASE/'manifest.json').items():assert __import__('hashlib').sha256((BASE/name).read_bytes()).hexdigest()==digest
    plan=read(BASE/'plan.json');events=read(BASE/'event_pool.json')['events'];domains=read(BASE/'topology.json')['selected_domains'];user=pwd.getpwnam('anbang')
    assert all(os.access(BASE/n,os.X_OK) for n in ('usage_wrapper','fm_metrics_wrapper')), 'Native wrappers require execute permission'
    assert not list(CG.glob('lias_amd16_*')), 'Another owned AMD16 batch is active'
    out=BASE/'runs';out.mkdir(exist_ok=False);groups=[];cgroups=[];children=[];jobs=[];completed=[]
    mounted=False;before=None;sampler=None;pc_session=None;result=dict(passed=False,error=None,formal_started=False,cleanup_errors=[])
    def drop(cg,rs):
        def place():
            (cg/'cgroup.procs').write_text(str(os.getpid()));(rs/'tasks').write_text(str(os.getpid()))
            os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
        return place
    try:
        for path,digest in ((ASSET/'assets_application/xapian/xapian_integrated','1bc955e5cb0268133fd2efabd73bb94a8a77e05e119048e549d81a9801d8ef8e'),
            (ASSET/'assets_freqmine/inst/amd64-linux.gcc/bin/freqmine','de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824'),
            (ASSET/'assets_freqmine/run/webdocs_250k.dat','18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce')):
            assert __import__('hashlib').sha256(path.read_bytes()).hexdigest()==digest
        assert len(domains)==4 and all(len(v)==4 for v in domains.values())
        for d,cpus in domains.items():
            for cpu in cpus:
                path=Path('/sys/devices/system/cpu/cpu%s'%cpu)
                assert (path/'cache/index3/id').read_text().strip()==d
                assert (path/'cache/index3/ways_of_associativity').read_text().strip()=='16'
                assert (path/'node0').exists()
        mounts=[s.split()[1] for s in Path('/proc/mounts').read_text().splitlines() if s.split()[2]=='resctrl']
        assert not mounts or str(ROOT) in mounts
        if not mounts:subprocess.run(['mount','-t','resctrl','resctrl',str(ROOT)],check=True);mounted=True
        before=(ROOT/'schemata').read_text();assert int((ROOT/'info/L3/cbm_mask').read_text(),16)==0xffff
        for kind in ('lc','be'):
            rs=ROOT/('anbang_amd16_%s_%s'%(os.getpid(),kind));rs.mkdir();groups.append(rs)
            cg=CG/('lias_amd16_%s_%s'%(os.getpid(),kind));cg.mkdir();cgroups.append(cg)
            (cg/'cpuset.mems').write_text('0');(cg/'memory.max').write_text(str(32*1024**3));(cg/'memory.swap.max').write_text('0')
        lc_rs,be_rs=groups;lc_cg,be_cg=cgroups
        def configure(n,ways):
            lc,be=partition(domains,n)
            (be_cg/'cpuset.cpus').write_text(cpulist(be));(lc_cg/'cpuset.cpus').write_text(cpulist(lc))
            return dict(lc_cpus=lc,be_cpus=be,lc_schemata=schemata(lc_rs,domains,(1<<ways)-1),
                be_schemata=schemata(be_rs,domains,0xffff^((1<<ways)-1)))
        allocation=configure(8,8)
        save(out/'resctrl_domain_probe.json',dict(passed=True,domains=domains,root_before=before,initial=allocation,
            max_probe=configure(12,12),info={p.name:p.read_text() for p in (ROOT/'info/L3').iterdir() if p.is_file()}))
        configure(8,8)
        # A controlled one-CPU load checks that software counters do not charge
        # its execution to another CPU, before relying on per-core occupancy.
        lc=allocation['lc_cpus'];log=(out/'clock_probe.log').open('w')
        worker=subprocess.Popen(['taskset','-c',str(lc[0]),str(ASSET/'pressure_worker'),'cpu'],stdout=log,stderr=log,preexec_fn=drop(lc_cg,lc_rs));children.append(worker)
        time.sleep(.2);sampler=TaskCPU([worker.pid],lc[:2]);t=time.monotonic();a=sampler.read();time.sleep(2);b=sampler.read();wall=time.monotonic()-t
        assert b[str(lc[0])]-a[str(lc[0])]>.5*wall
        assert b[str(lc[1])]-a[str(lc[1])]<.05*wall
        save(out/'per_core_clock_qualification.json',dict(passed=True,begin=a,end=b,wall_seconds=wall))
        sampler.close();sampler=None;kill_owned(lc_cg,user.pw_uid);worker.wait(timeout=5);log.close()
        def feed(replenish=True):
            if not plan['BE_enabled']:return
            for item in list(jobs):
                if item['process'].poll() is not None:
                    item['handle'].close();assert item['process'].returncode==0
                    payload=(out/item['log']).read_text();matches=re.findall(r'^LIAS_FM_METRICS (\{.*\})$',payload,re.M)
                    assert len(matches)==1 and 'transaction number is 250000' in payload
                    metric=json.loads(matches[0]);assert metric['exit_code']==0
                    completed.append(dict(log=item['log'],metrics=metric,transactions=250000));jobs.remove(item)
            while replenish and len(jobs)<4:
                name='BE_%03d.log'%len(children);handle=(out/name).open('w')
                p=subprocess.Popen([str(BASE/'fm_metrics_wrapper'),str(ASSET/'assets_freqmine/inst/amd64-linux.gcc/bin/freqmine'),str(ASSET/'assets_freqmine/run/webdocs_250k.dat'),'11000'],cwd=out,
                    env={**os.environ,'OMP_NUM_THREADS':'2','OMP_DYNAMIC':'FALSE','OMP_PROC_BIND':'FALSE'},stdout=handle,stderr=handle,preexec_fn=drop(be_cg,be_rs))
                children.append(p);jobs.append(dict(process=p,handle=handle,log=name))

        rows=[]
        for case in plan['cases']:
            threads=case['threads'];qps=case['qps'];cores=case['cores'];ways=case['ways'];result['formal_started']=case['formal'];BE_start=None;switched=False;job_offset=len(completed)
            allocation=configure(cores,ways);name=case['name'];folder=out/name;folder.mkdir();os.chown(folder,user.pw_uid,user.pw_gid)
            (folder/'RPS_NOW').write_text(str(qps)+'\n');os.chown(folder/'RPS_NOW',user.pw_uid,user.pw_gid)
            env={**os.environ,'LD_LIBRARY_PATH':str(ASSET/'assets_application/xapian/xapian-core-1.2.13/install/lib'),
                'TBENCH_QPS':str(qps),'TBENCH_MAXREQS':str(case['expected_records']),'TBENCH_WARMUPREQS':str(qps*10),
                'TBENCH_RANDSEED':str(case['seed']),'TBENCH_MINSLEEPNS':'100000','TBENCH_TERMS_FILE':str(ASSET/'assets_inputs/tailbench.inputs/xapian/terms.in')}
            log=(folder/'application.log').open('w');p=subprocess.Popen([str(BASE/'usage_wrapper'),str(folder/'app.pid'),str(folder/'cpu_usage.json'),
                str(ASSET/'assets_application/xapian/xapian_integrated'),'-n',str(threads),'-d',str(ASSET/'assets_inputs/tailbench.inputs/xapian/wiki'),'-r','1000000000'],cwd=folder,env=env,stdout=log,stderr=log,preexec_fn=drop(lc_cg,lc_rs));children.append(p)
            begin=time.monotonic();pid=None;tids=[];previous=None;stable_count=0
            while time.monotonic()-begin<15:
                assert p.poll() is None
                try:
                    pid=int((folder/'app.pid').read_text());tids=sorted(int(t.name) for t in Path('/proc',str(pid),'task').iterdir())
                    stable_count=stable_count+1 if tids==previous and len(tids)==threads else 0;previous=tids
                    if stable_count>=3:break
                except (FileNotFoundError,ValueError):pass
                time.sleep(.02)
            assert len(tids)==threads and stable_count>=3
            def apply(n,w):
                nonlocal allocation
                allocation=configure(n,w)
                assert all(os.sched_getaffinity(tid)==set(allocation['lc_cpus']) for tid in tids)
                return allocation
            pc_session=Live(folder,tids,begin,case,apply,read(BASE/'sensor_definitions.json'),plan['features'],events,BASE/'model_arrays.npz',plan['initial_tau'])
            sampler=TaskCPU(tids,[c for v in domains.values() for c in v]);last=(time.monotonic(),sampler.read(),cpuuse(be_cg),cpuuse(lc_cg));trace=[];roi=None;reports=[];payload=None;thread_trace=[dict(seconds=time.monotonic()-begin,tasks=thread_snapshot(pid,tids))]
            while p.poll() is None:
                assert time.monotonic()-begin<1500,'Xapian case deadline; do not convert incomplete output into a result'
                if roi is not None:
                    if time.monotonic()-roi>=45 and BE_start is None:BE_start=time.monotonic()
                    if time.monotonic()-roi>=65 and not switched:(folder/'RPS_NOW').write_text(str(case['high_qps'])+'\n');switched=True
                if BE_start is not None:feed()
                time.sleep(.2);now=time.monotonic()
                report=folder/'latency_of_last_second.txt'
                if report.exists():
                    text=report.read_text();f=text.strip().splitlines()
                    if text!=payload and len(f)==3:
                        try:item=dict(seconds=now-begin,requests=int(f[1][4:]),p99_ns=int(f[2]))
                        except ValueError:item=None
                        if item is not None and item['requests']>0 and item['p99_ns']>0:
                            reports.append(item);payload=text
                            if roi is None:roi=now
                pc_session.tick(roi)
                if now-last[0]>=1:
                    cpu=sampler.read();be_cpu=cpuuse(be_cg);lc_cpu=cpuuse(lc_cg);dt=now-last[0]
                    thread_trace.append(dict(seconds=now-begin,tasks=thread_snapshot(pid,tids)))
                    per_cpu={c:(cpu[c]-last[1][c])/dt for c in cpu};cg_use=(lc_cpu-last[3])/dt
                    assert abs(sum(per_cpu.values())-cg_use)<=max(.3,.1*cores),'Task-clock/cgroup scope mismatch'
                    assert sum(v for c,v in per_cpu.items() if int(c) not in allocation['lc_cpus'])<.05
                    trace.append(dict(seconds=now-begin,ROI=roi is not None and last[0]>=roi,LC_core_use=per_cpu,LC_cgroup_actual_cores=cg_use,BE_actual_cores=(be_cpu-last[2])/dt,allocated_LC_cores=pc_session.cores,allocated_BE_cores=16-pc_session.cores,LC_ways=pc_session.ways))
                    last=(now,cpu,be_cpu,lc_cpu)
            sampler.close();sampler=None;p.wait(timeout=5);log.close();assert p.returncode==0
            frames=pc_session.stop()
            feed(False);BE_end=time.monotonic();censored=len(jobs)
            kill_owned(be_cg,user.pw_uid)
            for item in jobs:item['process'].wait(timeout=5);item['handle'].close()
            jobs.clear()
            be_record=dict(start_monotonic=BE_start,end_monotonic=BE_end,completed_jobs=completed[job_offset:],right_censored_jobs=censored,
                completed_transactions_per_supply_second=len(completed[job_offset:])*250000/(BE_end-BE_start) if BE_start else None,
                full_job_throughputs=[250000/j['metrics']['wall_seconds'] for j in completed[job_offset:]])
            save(folder/'BE_results.json',be_record)
            assert pc_session.process.returncode in (0,-2,130)
            complete=[f for f in frames if f['full_interval'] and roi is not None and f['begin_seconds']>=roi-begin]
            valid=[f for f in complete if f['valid']]
            totals={e:sum(f['events'].get(e,{}).get('count') or 0 for f in frames)/1e9 for e in ('cpu-clock','task-clock')}
            usage=read(folder/'cpu_usage.json')['cpu_seconds'];ratios={e:v/usage for e,v in totals.items()}
            pc_check=dict(passed=False,interval_ms=case['interval_ms'],complete_ROI_frames=len(complete),valid_ROI_frames=len(valid),
                valid_fraction=len(valid)/len(complete) if complete else 0,clock_ratios_to_native_rusage=ratios,
                target_tids=tids,perf_returncode=pc_session.process.returncode)
            pc_check['passed']=len(valid)>=(40 if case['interval_ms']==1000 else 90) and pc_check['valid_fraction']>=.95 and all(.9<=v<=1.1 for v in ratios.values())
            save(folder/'frames.json',frames);save(folder/'PC_qualification.json',pc_check);pc_session=None
            assert pc_check['passed'],pc_check
            raw=(folder/'lats.bin').read_bytes();assert len(raw)%24==0
            records=list(struct.iter_unpack('<QQQ',raw));assert abs(len(records)-case['expected_records'])<=threads-1
            assert all(q+s==t and t>0 for q,s,t in records)
            latency=sorted(t for q,s,t in records);active=[s for s in trace if s['ROI']]
            assert len(active)>=10
            row=dict(name=name,qps=qps,LC_cores=cores,LC_ways=ways,allocation=allocation,threads=threads,seed=case['seed'],role=case['role'],mode=case['mode'],formal=case['formal'],BE=be_record,PC_qualification=pc_check,
                begin_monotonic_seconds=begin,ROI_monotonic_seconds=roi,end_monotonic_seconds=time.monotonic(),
                native_CPU_usage=read(folder/'cpu_usage.json'),
                measured_requests=len(records),P99_ms=latency[math.ceil(.99*len(latency))-1]/1e6,
                violation_fraction=sum(t>10000000 for t in latency)/len(latency),
                LC_actual_cores=sum(sum(s['LC_core_use'].values()) for s in active)/len(active),
                BE_actual_cores=sum(s['BE_actual_cores'] for s in active)/len(active))
            save(folder/'thread_trace.json',thread_trace);save(folder/'cpu_trace.json',trace);save(folder/'reports.json',reports);save(folder/'summary.json',row);rows.append(row)
            save(out/'progress.json',dict(completed=len(rows),total=plan['case_count'],latest=row));print(json.dumps(row),flush=True)
        result.update(passed=True,completed_rows=len(rows),PMU_qualification_passed=all(r['PC_qualification']['passed'] for r in rows),
            BE_enabled=True,formal_started=True,RF_training_started=False,tau_candidate_created=False)
    except Exception as error:
        __import__('traceback').print_exc();result['error']=repr(error)
    finally:
        if pc_session:
            try:pc_session.stop()
            except Exception as error:result['cleanup_errors'].append(repr(error))
        if sampler:sampler.close()
        for cg in reversed(cgroups):
            try:kill_owned(cg,user.pw_uid)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        for p in children:
            try:p.wait(timeout=5)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        for item in jobs:item['handle'].close()
        for path in list(reversed(cgroups))+list(reversed(groups)):
            try:path.rmdir()
            except Exception as error:result['cleanup_errors'].append(repr(error))
        result['root_schemata_unchanged']=before is not None and (ROOT/'schemata').read_text()==before
        if mounted:
            try:subprocess.run(['umount',str(ROOT)],check=True)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        result['passed'] &= not result['cleanup_errors'] and result['root_schemata_unchanged']
        save(out/'exit.json',result)
    print(json.dumps(result,indent=2));return 0 if result['passed'] else 1
if __name__=='__main__':raise SystemExit(main())
