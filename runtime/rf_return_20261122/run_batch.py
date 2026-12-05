"""Run one application's bounded checks under the shared hardware lock."""
import argparse
import contextlib
import fcntl
import shutil
import signal
from pathlib import Path
from design import HERE,ROOT,APP_NAME,read,save,cases,parameters,spec,sha
from support import state,require_idle,identities,load_base,asset_check

def run(a):
    assert a.execute
    def terminate(signum,frame):raise KeyboardInterrupt(signum)
    for signum in [signal.SIGTERM,signal.SIGHUP]:signal.signal(signum,terminate)
    from case_engine import run_case
    with contextlib.ExitStack() as stack:
        for path in [ROOT/'xapian_experiment.lock',HERE/'acquisition.lock']:
            f=stack.enter_context(path.open('a'));fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        frozen=identities();before=state();require_idle(before);asset_check()
        assert before['cpu_pmu_mux_interval_ms']=='4'
        root=a.out.resolve();root.mkdir(parents=True,exist_ok=False);snapshot=root/'source_snapshot';snapshot.mkdir()
        for name in read(HERE/'source_files.json'):
            dest=snapshot/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(HERE/name,dest)
        rows=cases(a.phase);tau=read(HERE/'app_specs.json')[APP_NAME]['tau']
        save(root/'protocol.json',dict(phase=a.phase,application=APP_NAME,parameters=parameters(),cases=rows,tau=tau))
        save(root/'manifest.json',dict(source_identities=frozen,calibration=dict(tau=tau,origin='Existing independent application calibration')))
        save(root/'state_before.json',before);completed=[]
        try:
            for c in rows:
                require_idle(state());assert identities()==frozen
                save(root/'progress.json',dict(running=c['id'],completed=len(completed),planned=len(rows)))
                print(f'[Short check started] {c["id"]}',flush=True)
                r=run_case(root,c,parameters(c),tau,load_base(),frozen);completed.append(r)
                print(f'[Short check finished] {c["id"]} status={r["status"]} RF={r["RF_calls"]} actions={len(r["actions"])}',flush=True)
                if r['status']!='passed':raise RuntimeError('Retained technical failure; no automatic hardware retry')
        finally:
            after=state();restored=before==after and identities()==frozen
            save(root/'final_state_audit.json',dict(passed=restored,after=after))
            summary=dict(planned=len(rows),completed=len(completed),all_passed=restored and len(completed)==len(rows) and all(r['status']=='passed' for r in completed))
            save(root/'batch_summary.json',summary);save(root/'progress.json',dict(summary,running=None))
        assert restored
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['technical'],required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--execute',action='store_true');run(p.parse_args())
