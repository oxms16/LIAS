"""User-started nine-case matrix; audit every physical run, no outcome filtering."""
import fcntl
import os
import pwd
import time
from common_io import BASE,read,sha,save
from admin_realbe import run
from formal_audit import audit_case


def main():
    assert os.geteuid()==0,'Administrator must launch with sudo'
    lock=(BASE/'batch.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    gate=read(BASE/'formal_readiness.json')
    assert gate['passed'] and gate['source_manifest_sha256']==sha(BASE/'source_manifest.json')
    plan=read(BASE/'plan.json');assert len(plan['cases'])==9
    assert not any((BASE/'runs'/case['name']).exists() for case in plan['cases'])
    user=pwd.getpwnam('anbang');batch=BASE/'batch';batch.mkdir(exist_ok=False)
    status=dict(passed=False,completed=0,total=9,active=None,started_unix=time.time(),
        source_manifest_sha256=sha(BASE/'source_manifest.json'),formal_evaluation=True,cases=[])
    save(batch/'started.json',status);save(batch/'status.json',status)
    try:
        for case in plan['cases']:
            for path,digest in gate['assets'].items():assert sha(__import__('pathlib').Path(path))==digest,path
            status['active']=case['name'];save(batch/'status.json',status)
            print('START %s/9 %s'%(case['ordinal'],case['name']),flush=True)
            result=run(case,plan,user);assert result['passed'],result
            audit=audit_case(case)
            status['cases'].append({k:v for k,v in audit.items() if k!='artifact_hashes'})
            status['completed']+=1;status['active']=None;save(batch/'status.json',status)
            print('DONE %s/9 %s P99=%.3fms BE=%.3f/s overlap=%.1f%% RF=%s actions=%s'%(
                case['ordinal'],case['name'],audit['P99_ms'],audit['BE_throughput'],100*audit['BE_overlap_fraction'],
                audit['RF_calls'],audit['actions']),flush=True)
            if case['ordinal']<9:time.sleep(plan['cooldown_seconds'])
        status['passed']=True
        status['all_BE_full_LC_overlap']=all(row['BE_full_LC_overlap'] for row in status['cases'])
        print('FORMAL9 COMPLETE; all full BE overlaps=%s'%status['all_BE_full_LC_overlap'],flush=True)
    except Exception as error:status['error']=repr(error);print('FORMAL9 FAILED: '+repr(error),flush=True)
    finally:
        status['ended_unix']=time.time();save(batch/'status.json',status);save(batch/'exit.json',status)
        save(BASE/'progress.json',dict(completed=status['completed'],total=9,active=None,LC_running=False,
            BE_running=False,passed=status['passed'],terminal=True,error=status.get('error')))
    return 0 if status['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
