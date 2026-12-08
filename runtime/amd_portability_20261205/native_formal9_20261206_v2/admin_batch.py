"""Bounded native owned LC/idle-BE partitions; execute only counter requests."""
import fcntl
import os
from pathlib import Path
import pwd
import re
import signal
import subprocess
import time
from common_io import BASE,read,sha,save
from root_group import ROOT,owned_pids


def mask(group,value):
    lines=[]
    for line in (group/'schemata').read_text().splitlines():
        resource,values=line.split(':',1)
        if resource.strip()=='L3':
            parts=[]
            for entry in values.strip().split(';'):
                key,old=entry.split('=');parts.append(key+'='+('%04x'%value if key.strip()=='11' else old))
            values=';'.join(parts)
        lines.append(resource+':'+values)
    (group/'schemata').write_text('\n'.join(lines)+'\n')
    actual=(group/'schemata').read_text()
    assert re.search(r'(?:L3:|;)11=%04x(?:;|\s|$)'%value,actual)
    return actual


def run(case,plan,user):
    out=BASE/'runs'/case['name'];out.mkdir(exist_ok=False);os.chown(out,user.pw_uid,user.pw_gid)
    prefix='anbang_counter_%s'%os.getpid();lc=ROOT/(prefix+'_lc');be=ROOT/(prefix+'_be')
    mounted=False;created=[];child=witness=None;before=None
    result=dict(passed=False,error=None,cleanup_errors=[],actions=[],case=case['name'])
    def drop(group):
        def place():
            (group/'tasks').write_text(str(os.getpid()));os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
        return place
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
        witness=subprocess.Popen(['taskset','-c','46,47','sleep','300'],preexec_fn=drop(be))
        env={**os.environ,'HOME':user.pw_dir,'USER':'anbang','LOGNAME':'anbang','PYTHONPATH':str(BASE/'tools/numpy_2_2_6')}
        child=subprocess.Popen(['/usr/bin/python3','-u',str(BASE/'run_case.py'),case['name']],cwd=BASE,env=env,preexec_fn=drop(lc))
        start=time.monotonic();handled=set();cores,ways=2,8;peak=0
        while child.poll() is None:
            assert time.monotonic()-start<plan['root_deadline_seconds'],'Root case deadline'
            assert witness.poll() is None,'Idle BE witness exited unexpectedly'
            app_pid=out/'app.pid'
            if app_pid.exists():
                pid=int(app_pid.read_text());task=Path('/proc',str(pid),'task')
                if task.exists():
                    tids={p.name for p in task.iterdir()};members=set((lc/'tasks').read_text().split())
                    assert {tid for tid in tids if Path('/proc',tid).exists()}<=members
                    peak=max(peak,len(tids))
            for request_path in sorted(out.glob('request_*.json')):
                if request_path.name in handled:continue
                request=read(request_path);pid=request['target_pid']
                assert request['action_role']=='counter_triggered' and request['changes_resources']
                assert request['from_cores']==cores and request['from_ways']==ways
                target_c,target_w=request['to_cores'],request['to_ways']
                assert cores<=target_c<=3 and ways<=target_w<=12 and target_w in (8,10,12)
                assert (target_c,target_w)!=(cores,ways)
                assert pid==int(app_pid.read_text())
                assert Path('/proc',str(pid),'exe').resolve()==(BASE/'assets_application/xapian/xapian_integrated').resolve()
                tids=list(Path('/proc',str(pid),'task').iterdir());assert len(tids)==10
                for tid in tids:
                    assert int(re.search(r'^Uid:\s+(\d+)',(tid/'status').read_text(),re.M)[1])==user.pw_uid
                    assert os.sched_getaffinity(int(tid.name))==set(range(44,44+cores))
                # Shrink the donor before expanding LC; masks remain disjoint.
                donor=set(range(44+target_c,48));receiver=set(range(44,44+target_c))
                os.sched_setaffinity(witness.pid,donor)
                be_mask=0xffff^((1<<target_w)-1);be_text=mask(be,be_mask)
                lc_text=mask(lc,(1<<target_w)-1)
                for tid in tids:os.sched_setaffinity(int(tid.name),receiver)
                assert all(os.sched_getaffinity(int(tid.name))==receiver for tid in tids)
                assert os.sched_getaffinity(witness.pid)==donor
                assert not receiver&donor and receiver|donor=={44,45,46,47}
                assert {tid.name for tid in tids}<=set((lc/'tasks').read_text().split())
                assert str(witness.pid) in (be/'tasks').read_text().split()
                assert (ROOT/'schemata').read_text()==before
                response=dict(passed=True,id=request['id'],verified_monotonic=time.monotonic(),
                    lc_cpus=sorted(receiver),BE_cpus=sorted(donor),lc_mask='%04x'%((1<<target_w)-1),BE_mask='%04x'%be_mask,
                    lc_schemata=lc_text,BE_schemata=be_text,application_tids=[int(tid.name) for tid in tids],
                    managed_CPU_budget=4,managed_way_budget=16,BE_role='idle allocation witness')
                save(out/('response_%03d.json'%request['id']),response)
                result['actions'].append(response);handled.add(request_path.name);cores,ways=target_c,target_w
            time.sleep(.025)
        assert child.returncode==0 and peak==10
        quality=read(out/'result.json');assert quality['passed'],quality
        result.update(passed=True,child_exit=child.returncode,app_threads_in_group_peak=peak,
                      counter_triggered_closedloop_qualified=quality['counter_triggered_closedloop_qualified'])
    except Exception as error:result['error']=repr(error)
    finally:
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
        for process in (child,witness):
            if process:
                try:process.wait(timeout=5)
                except Exception as error:result['cleanup_errors'].append(repr(error))
        result['root_schemata_unchanged']=before is not None and (ROOT/'schemata').read_text()==before
        if mounted:
            try:subprocess.run(['umount',str(ROOT)],check=True)
            except Exception as error:result['cleanup_errors'].append(repr(error))
        result['cleanup_passed']=not result['cleanup_errors'] and not any(g.exists() for g in created)
        result['mounted_here']=mounted
        result['passed'] &= result['cleanup_passed'] and result['root_schemata_unchanged']
        save(out/'admin_result.json',result)
    return result


def main():
    assert os.geteuid()==0,'Administrator must launch with sudo'
    lock=(BASE/'batch.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    assert read(BASE/'offline_qualification.json')['passed']
    assert read(BASE/'offline_qualification.json')['source_manifest_sha256']==sha(BASE/'source_manifest.json')
    old=BASE.parent/'native_online_technical_20261206'
    assert read(old/'action_qualification.json')['passed']
    plan=read(BASE/'plan.json');user=pwd.getpwnam('anbang')
    batch=BASE/'batch';batch.mkdir(exist_ok=False)
    status=dict(passed=False,completed=0,total=len(plan['cases']),active=None,started_unix=time.time(),
                source_manifest_sha256=sha(BASE/'source_manifest.json'),qualified_cases=[])
    save(batch/'started.json',status)
    try:
        for case in plan['cases']:
            status['active']=case['name'];save(batch/'status.json',status)
            print('START %s/%s %s'%(status['completed']+1,status['total'],case['name']),flush=True)
            result=run(case,plan,user);assert result['passed'],result
            status['completed']+=1;status['active']=None
            if result['counter_triggered_closedloop_qualified']:status['qualified_cases'].append(case['name'])
            save(batch/'status.json',status)
            print('DONE %s/%s %s coverage=%s'%(status['completed'],status['total'],case['name'],result['counter_triggered_closedloop_qualified']),flush=True)
        status['passed']=True;status['counter_triggered_closedloop_qualified']=len(status['qualified_cases'])==len(plan['cases'])
        print('BATCH COMPLETE; counter coverage=%s'%status['counter_triggered_closedloop_qualified'],flush=True)
    except Exception as error:status['error']=repr(error);print('BATCH FAILED: '+repr(error),flush=True)
    finally:
        status['ended_unix']=time.time();save(batch/'status.json',status);save(batch/'exit.json',status)
    return 0 if status['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
