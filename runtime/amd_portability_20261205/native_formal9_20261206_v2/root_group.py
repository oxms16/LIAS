"""Root-side temporary task group; child executes after dropping user privileges."""
import os
from pathlib import Path
import pwd
import re
import signal
import subprocess
import time

ROOT=Path('/sys/fs/resctrl')


def owned_pids(group,uid):
    result=set()
    if not group.exists():return result
    for tid in (group/'tasks').read_text().split():
        try:
            text=Path('/proc',tid,'status').read_text()
            assert int(re.search(r'^Uid:\s+(\d+)',text,re.M)[1])==uid
            result.add(int(re.search(r'^Tgid:\s+(\d+)',text,re.M)[1]))
        except FileNotFoundError:pass
    return result


def execute(command,ways,cwd):
    assert os.geteuid()==0 and ways in (8,12)
    user=pwd.getpwnam('anbang');group=ROOT/('anbang_profile_%s'%os.getpid())
    mounted=created=False;before=None;child=None
    result=dict(passed=False,error=None,cleanup_errors=[],domain=11,ways=ways,root_unchanged=False)
    try:
        mounts=[s.split()[1] for s in Path('/proc/mounts').read_text().splitlines() if s.split()[2]=='resctrl']
        assert not mounts or str(ROOT) in mounts
        if not mounts:
            subprocess.run(['mount','-t','resctrl','resctrl',str(ROOT)],check=True);mounted=True
        before=(ROOT/'schemata').read_text()
        assert int((ROOT/'info/L3/cbm_mask').read_text(),16)==0xffff
        assert Path('/sys/devices/system/cpu/cpu44/cache/index3/id').read_text().strip()=='11'
        assert Path('/sys/devices/system/cpu/cpu47/cache/index3/id').read_text().strip()=='11'
        assert Path('/sys/devices/system/cpu/cpu40/cache/index3/id').read_text().strip()!='11'
        group.mkdir();created=True
        text=(group/'schemata').read_text()
        lines=[];found=False;mask=(1<<ways)-1
        for line in text.splitlines():
            resource,values=line.split(':',1)
            if resource.strip()=='L3':
                parts=[]
                for part in values.strip().split(';'):
                    key,value=part.split('=')
                    if key.strip()=='11':value='%04x'%mask;found=True
                    parts.append(key+'='+value)
                values=';'.join(parts)
            lines.append(resource+':'+values)
        assert found
        (group/'schemata').write_text('\n'.join(lines)+'\n')
        actual=(group/'schemata').read_text()
        assert re.search(r'(?:L3:|;)11=%04x(?:;|\s|$)'%mask,actual)
        result['schemata']=actual;result['root_before']=before
        def place_and_drop():
            (group/'tasks').write_text(str(os.getpid()))
            os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
        child=subprocess.Popen(command,cwd=cwd,env={**os.environ,'HOME':user.pw_dir,'USER':'anbang','LOGNAME':'anbang'},
                               preexec_fn=place_and_drop)
        start=time.monotonic();observations=[]
        while child.poll() is None:
            if time.monotonic()-start>110:raise TimeoutError('Profile case exceeded 110 s')
            members=set((group/'tasks').read_text().split());apps=[];workers=[]
            for tid in members:
                try:
                    exe=os.readlink('/proc/'+tid+'/exe')
                    if exe.endswith('/xapian_integrated'):
                        apps.append(tid)
                        status=Path('/proc',tid,'status').read_text()
                        tgid=re.search(r'^Tgid:\s+(\d+)',status,re.M)[1]
                        threads={p.name for p in Path('/proc',tgid,'task').iterdir()}
                        current=set((group/'tasks').read_text().split())
                        assert {t for t in threads if Path('/proc',t).exists()}<=current
                    elif exe.endswith('/pressure_worker'):workers.append(tid)
                except FileNotFoundError:pass
            observations.append(dict(seconds=time.monotonic()-start,app_threads=apps,pressure_threads=workers))
            time.sleep(.1)
        result['exit']=child.returncode;result['membership']=observations
        assert child.returncode==0
        assert max((len(s['app_threads']) for s in observations),default=0)==10
        result['passed']=True
    except Exception as e:result['error']=repr(e)
    finally:
        if created:
            try:
                for pid in owned_pids(group,user.pw_uid):
                    try:os.kill(pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                deadline=time.monotonic()+5
                while owned_pids(group,user.pw_uid) and time.monotonic()<deadline:time.sleep(.05)
                for pid in owned_pids(group,user.pw_uid):
                    try:os.kill(pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                if child:child.wait(timeout=5)
                time.sleep(.05);group.rmdir()
            except Exception as e:result['cleanup_errors'].append(repr(e))
        if before is not None:result['root_unchanged']=(ROOT/'schemata').read_text()==before
        if mounted:
            try:subprocess.run(['umount',str(ROOT)],check=True)
            except Exception as e:result['cleanup_errors'].append(repr(e))
        result['cleanup_passed']=not result['cleanup_errors'] and not group.exists()
        result['mounted_here']=mounted
    result['passed'] &= result['cleanup_passed'] and result['root_unchanged']
    return result
