"""Run one application's bounded checks under the shared hardware lock."""
import argparse
import contextlib
import fcntl
import shutil
import signal
import importlib.util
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
        source=read(HERE/'app_specs.json')[APP_NAME]['tau_source']
        save(root/'manifest.json',dict(source_identities=frozen,calibration=dict(tau=tau,**source)))
        save(root/'state_before.json',before);completed=[]
        pmu_path=ROOT/'mixed_svm_v3_20261114/pmu.py'
        module=importlib.util.spec_from_file_location('owned_pmu',pmu_path)
        pmu_module=importlib.util.module_from_spec(module);module.loader.exec_module(pmu_module)
        pmu=pmu_module.PMUScope(root,1)
        try:
            pmu.enter()
            for c in rows:
                current=state();require_idle(current)
                assert current['cpu_pmu_mux_interval_ms']=='1' and identities()==frozen
                save(root/'progress.json',dict(running=c['id'],completed=len(completed),planned=len(rows)))
                print(f'[Run started] {c["id"]}',flush=True)
                r=run_case(root,c,parameters(c),tau,load_base(),frozen);completed.append(r)
                print(f'[Run finished] {c["id"]} status={r["status"]} RF={r["RF_calls"]} actions={len(r["actions"])}',flush=True)
                if r['status']!='passed':raise RuntimeError('Retained technical failure; no automatic hardware retry')
        finally:
            pmu.restore()
            after=state();restored=before==after and identities()==frozen
            save(root/'final_state_audit.json',dict(passed=restored,after=after))
            summary=dict(planned=len(rows),completed=len(completed),all_passed=restored and len(completed)==len(rows) and all(r['status']=='passed' for r in completed))
            save(root/'batch_summary.json',summary);save(root/'progress.json',dict(summary,running=None))
        assert restored
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['technical','evaluation'],required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--execute',action='store_true');run(p.parse_args())
