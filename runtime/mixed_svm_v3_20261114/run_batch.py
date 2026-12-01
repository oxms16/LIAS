"""Four technical runs or24 user-launched fixed-resource mixed-source runs."""
import argparse
import contextlib
import fcntl
import shutil
import signal
from pmu import PMUScope
from pathlib import Path
from design import HERE,ROOT,SOURCES,cases,parameters,save
from support import state,require_idle,identities,load_base,asset_check

def run(a):
    assert a.execute
    def terminate(signum,frame):raise KeyboardInterrupt(signum)
    signal.signal(signal.SIGTERM,terminate);signal.signal(signal.SIGHUP,terminate)
    from engine import run_case
    with contextlib.ExitStack() as stack:
        for p in [ROOT/'xapian_experiment.lock',HERE/'acquisition.lock']:
            lock=stack.enter_context(p.open('a'));fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        frozen=identities();before=state();require_idle(before);asset_check()
        root=a.out.resolve();root.mkdir(parents=True,exist_ok=False);snapshot=root/'source_snapshot';snapshot.mkdir()
        for n in SOURCES:shutil.copyfile(HERE/n,snapshot/n)
        rows=cases(a.phase);save(root/'protocol.json',dict(phase=a.phase,parameters=parameters(),cases=rows))
        save(root/'manifest.json',dict(source_identities=frozen));save(root/'state_before.json',before);completed=[]
        pmu=PMUScope(root,parameters()['source_spec']['pmu_mux_interval_ms'])
        try:
            pmu.enter()
            for case in rows:
                assert identities()==frozen;require_idle(state())
                save(root/'progress.json',dict(running=case['id'],ordinal=case['ordinal'],planned=len(rows),completed=len(completed)))
                r=run_case(root,case,parameters(case),load_base(),frozen);completed.append(r)
                if r['status']!='passed':raise RuntimeError('Retained technical failure; no automatic retry')
        finally:
            pmu.restore()
            after=state();restored=after==before and identities()==frozen
            save(root/'final_state_audit.json',dict(passed=restored,after=after))
            summary=dict(planned=len(rows),completed=len(completed),passed=sum(r['status']=='passed' for r in completed),
                         all_passed=restored and len(completed)==len(rows) and all(r['status']=='passed' for r in completed))
            save(root/'batch_summary.json',summary);save(root/'progress.json',{**summary,'running':None})
        assert restored
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['smoke','evaluation'],required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--execute',action='store_true');run(p.parse_args())
