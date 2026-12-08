"""One original-binary productive FM co-run with private cpuset/resctrl."""
import fcntl
import os
from pathlib import Path
import pwd
import re
import signal
import subprocess
import time
from common_io import BASE,read,sha,save
from productive_BE import ProductiveBE
from root_group import ROOT,owned_pids
from admin_batch import mask


def run(case,plan,user):
    out=BASE/'runs'/case['name'];out.mkdir(exist_ok=False);os.chown(out,user.pw_uid,user.pw_gid)
    prefix='anbang_realbe_%s'%os.getpid();lc=ROOT/(prefix+'_lc');be=ROOT/(prefix+'_be')
    mounted=False;created=[];child=None;productive=None;before=None;observations=[]
    result=dict(passed=False,error=None,cleanup_errors=[],actions=[],case=case['name'])
    try:
        assert 'AuthenticAMD' in Path('/proc/cpuinfo').read_text()
        assert Path('/sys/devices/system/cpu/smt/control').read_text().strip()=='on'
        assert all(Path('/sys/devices/system/cpu/cpu%s/cache/index3/id'%c).read_text().strip()=='11' for c in (44,45,46,47))
        mounts=[line.split()[1] for line in Path('/proc/mounts').read_text().splitlines() if line.split()[2]=='resctrl']
        assert not mounts or str(ROOT) in mounts
        if not mounts:subprocess.run(['mount','-t','resctrl','resctrl',str(ROOT)],check=True);mounted=True
        before=(ROOT/'schemata').read_text();result['root_before']=before
        assert int((ROOT/'info/L3/cbm_mask').read_text(),16)==0xffff
        for group in (lc,be):group.mkdir();created.append(group)
        result['initial_lc_schemata']=mask(lc,0x00ff);result['initial_BE_schemata']=mask(be,0xff00)
        productive=ProductiveBE(be,out,user,plan);productive.prepare()
        print('FM CPUSET STARTUP CHECK (intentional10s cutoff)',flush=True)
        productive.startup_check();print('FM CPUSET STARTUP PASSED; starting co-run',flush=True)
        def place_and_drop():
            (lc/'tasks').write_text(str(os.getpid()));os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
        env={**os.environ,'HOME':user.pw_dir,'USER':'anbang','LOGNAME':'anbang','PYTHONPATH':str(BASE/'tools/numpy_2_2_6')}
        child=subprocess.Popen(['/usr/bin/python3','-u',str(BASE/'run_case.py'),case['name']],cwd=BASE,env=env,preexec_fn=place_and_drop)
        start=time.monotonic();handled=set();cores,ways=2,8;peak=0;last_observed=0;BE_start=None;fm_peak=0
        while child.poll() is None or (productive.process is not None and productive.process.poll() is None):
            assert time.monotonic()-start<plan['root_deadline_seconds'],'Root co-run/drain deadline'
            assert child.poll() in (None,0),'LC exited unsuccessfully; stop BE without throughput result'
            app_pid=out/'app.pid'
            if app_pid.exists():
                pid=int(app_pid.read_text());task=Path('/proc',str(pid),'task')
                if task.exists():
                    tids={p.name for p in task.iterdir()};members=set((lc/'tasks').read_text().split())
                    assert {tid for tid in tids if Path('/proc',tid).exists()}<=members;peak=max(peak,len(tids))
            if (out/'BE_start_request.json').exists() and productive.process is None:
                request=read(out/'BE_start_request.json');assert request['role']=='productive_fixed_work_freqmine'
                productive.start(set(range(44+cores,48)));BE_start=time.monotonic()
                print('BE START: one250000-transaction task; OMP2',flush=True)
            if productive.process is not None:
                if productive.process.poll() is None:assert time.monotonic()-BE_start<plan['BE_deadline_seconds'],'BE incomplete at deadline; no throughput result'
                else:assert productive.process.returncode==0,'Freqmine unsuccessful exit'
            if time.monotonic()-last_observed>=1:
                observation=productive.observe();observations.append(observation)
                fm_peak=max(fm_peak,sum(t['executable']==str(productive.exe) for t in observation['tasks']))
                save(out/'BE_observations.json',observations);last_observed=time.monotonic()
                save(BASE/'progress.json',dict(case=case['name'],elapsed_seconds=time.monotonic()-start,
                    LC_running=child.poll() is None,BE_started=productive.process is not None,
                    BE_running=productive.process is not None and productive.process.poll() is None,cores=cores,ways=ways))
            for request_path in sorted(out.glob('request_*.json')):
                if request_path.name in handled:continue
                assert case['mode']!='S','Static must never request resource changes'
                request=read(request_path);pid=request['target_pid']
                assert request['action_role']=='counter_triggered' and request['changes_resources']
                assert request['from_cores']==cores and request['from_ways']==ways
                target_c,target_w=request['to_cores'],request['to_ways']
                assert cores<=target_c<=3 and ways<=target_w<=12 and target_w in (8,10,12)
                assert (target_c,target_w)!=(cores,ways) and pid==int(app_pid.read_text())
                if not Path('/proc',str(pid),'exe').exists():
                    deadline=time.monotonic()+.5;usage=None
                    while time.monotonic()<deadline:
                        try:
                            usage=read(out/'cpu_usage.json');break
                        except (FileNotFoundError,ValueError):time.sleep(.005)
                    assert usage is not None and usage['exit_code']==0,'App disappeared without successful native exit'
                    save(out/('response_%03d.json'%request['id']),dict(passed=True,id=request['id'],applied=False,normal_application_end_censored=True))
                    handled.add(request_path.name);continue
                assert Path('/proc',str(pid),'exe').resolve()==(BASE/'assets_application/xapian/xapian_integrated').resolve()
                tids=list(Path('/proc',str(pid),'task').iterdir());assert len(tids)==10
                for tid in tids:
                    assert int(re.search(r'^Uid:\s+(\d+)',(tid/'status').read_text(),re.M)[1])==user.pw_uid
                    assert os.sched_getaffinity(int(tid.name))==set(range(44,44+cores))
                donor=set(range(44+target_c,48));receiver=set(range(44,44+target_c))
                productive.set_cpus(donor)
                be_mask=0xffff^((1<<target_w)-1);be_text=mask(be,be_mask);lc_text=mask(lc,(1<<target_w)-1)
                for tid in tids:os.sched_setaffinity(int(tid.name),receiver)
                assert all(os.sched_getaffinity(int(tid.name))==receiver for tid in tids)
                assert not receiver&donor and receiver|donor=={44,45,46,47}
                assert {tid.name for tid in tids}<=set((lc/'tasks').read_text().split())
                observation=productive.observe();assert (ROOT/'schemata').read_text()==before
                response=dict(passed=True,id=request['id'],verified_monotonic=time.monotonic(),
                    lc_cpus=sorted(receiver),BE_cpus=sorted(donor),lc_mask='%04x'%((1<<target_w)-1),BE_mask='%04x'%be_mask,
                    lc_schemata=lc_text,BE_schemata=be_text,application_tids=[int(tid.name) for tid in tids],
                    managed_CPU_budget=4,managed_way_budget=16,BE_role='one productive fixed-work freqmine',
                    BE_running=observation['running'],BE_tasks=observation['tasks'],BE_cpuset_path=str(productive.cg))
                save(out/('response_%03d.json'%request['id']),response)
                result['actions'].append(response);handled.add(request_path.name);cores,ways=target_c,target_w
            time.sleep(.025)
        assert child.returncode==0 and peak==10
        quality=read(out/'result.json');assert quality['passed'],quality
        origin=read(out/'time_origin.json')['monotonic_seconds'];reports=read(out/'reports.json');assert reports
        work=productive.finish(origin,quality['LC_exit_seconds_observed'],reports[0]['observed_seconds'])
        dynamic=sum(a['BE_running'] and any(t['executable']==str(productive.exe) for t in a['BE_tasks']) for a in result['actions'])
        assert fm_peak==2 and work['LC_ROI_overlap_seconds']>0
        result.update(passed=True,child_exit=child.returncode,app_threads_in_group_peak=peak,
            BE_peak_FM_threads=fm_peak,BE_dynamic_updates_while_live=dynamic,BE_work=work,
            real_BE_qualified=True,BE_dynamic_update_covered=dynamic>=1,counter_triggered_closedloop_qualified=quality['counter_triggered_closedloop_qualified'])
        print('BE COMPLETE: %.3fs, %.3f transactions/s, LC overlap %.1f%%'%(work['wall_seconds'],work['throughput'],100*work['BE_overlap_fraction']),flush=True)
    except Exception as error:result['error']=repr(error)
    finally:
        if productive:
            try:productive.cleanup()
            except Exception as error:result['cleanup_errors'].append('BE_cpuset:'+repr(error))
        for group in reversed(created):
            try:
                for pid in owned_pids(group,user.pw_uid):
                    try:os.kill(pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                deadline=time.monotonic()+5
                while owned_pids(group,user.pw_uid) and time.monotonic()<deadline:time.sleep(.05)
                for pid in owned_pids(group,user.pw_uid):
                    try:os.kill(pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                group.rmdir()
            except Exception as error:result['cleanup_errors'].append(repr(error))
        if child:
            try:child.wait(timeout=5)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        result['root_schemata_unchanged']=before is not None and (ROOT/'schemata').read_text()==before
        if mounted:
            try:subprocess.run(['umount',str(ROOT)],check=True)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        result['cleanup_passed']=not result['cleanup_errors'] and not any(g.exists() for g in created) and (productive is None or not productive.cg.exists())
        result['mounted_here']=mounted;result['passed'] &= result['cleanup_passed'] and result['root_schemata_unchanged']
        save(out/'BE_observations.json',observations);save(out/'admin_result.json',result)
    return result

