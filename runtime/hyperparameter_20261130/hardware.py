"""Linux hardware runner. Planning is separate; execution requires explicit --execute."""
import argparse
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import sys
from protocol import HERE, EXPERIMENTS, SOURCE, read, write, sha, case
from calibrate import signature, from_run

def parameters_for(base, v):
    p=base.copy();p['hyperparameters']=v.copy()
    p.update(baseline_frames=20,ucl_window=v['window'],alpha=v['alpha'],ucl_L=v['scale'],
             iie_features=v['iie_features'],reference_qos_ms=[10],case_deadline_seconds=480)
    p['source_spec']=dict(p['source_spec'],role='Predeclared hyperparameter comparison',
                          learning_samples=v['learning_n'],learning_beta=v['beta'])
    return p

def validate_plan(plan):
    from protocol import FORMULA, DEFAULT
    if plan['schema']!=1 or plan['formula']!=FORMULA or plan['default']!=DEFAULT or plan['application']!='xapian':
        raise ValueError('Protocol/formula mismatch')
    if plan['family']=='replay':
        raise ValueError('Use replay.py for offline comparisons')
    for v in plan['variants']:
        if v['blocked'] or len(v['iie_features'])!=v['pc_count']:
            raise ValueError(f'Blocked variant {v["id"]}: {v["blocked"]}')

def run(a):
    if not a.execute:
        raise ValueError('Hardware execution requires --execute')
    if sys.platform!='linux':
        raise RuntimeError('Hardware collector requires the qualified Linux host')
    plan=read(a.plan);validate_plan(plan)
    runtime=a.runtime.resolve()
    if runtime.parent!=EXPERIMENTS.resolve() or runtime==SOURCE.resolve():
        raise ValueError('Expected isolated sibling runtime')
    origin=read(runtime/'hyperparameter_origin.json')
    if origin['original']!=plan['source_sha256']:
        raise ValueError('Plan/source snapshot mismatch')
    if any(sha(runtime/name)!=digest for name,digest in origin['derived'].items()):
        raise ValueError('Derived runtime changed after materialization')
    if sha(runtime/'models/xapian/model_identity.json')!=plan['model_identity_sha256']:
        raise ValueError('Model/feature metadata changed')
    if a.stage!='calibration' and not a.calibration:
        raise ValueError('--calibration batch directory required')
    if a.stage=='evaluation':
        qualification=read(a.qualification/'qualification.json') if a.qualification else {}
        if qualification.get('plan_sha256')!=sha(a.plan) or not qualification.get('passed') or qualification.get('runtime')!=origin['derived']:
            raise ValueError('Matching technical qualification required before evaluation')
    os.environ['LIAS_APPLICATION']='xapian'
    sys.path.insert(0,str(runtime))
    import fcntl
    from design import parameters, ROOT, APP_NAME
    from support import state, require_idle, identities, load_base, asset_check
    from case_engine import run_case
    if APP_NAME!='xapian':
        raise ValueError('Application import mismatch')
    def terminate(signum, frame):
        raise KeyboardInterrupt(signum)
    for sig in [signal.SIGTERM,signal.SIGHUP]:
        signal.signal(sig,terminate)
    rows=[]
    if a.stage=='calibration':
        unique={}
        for v in plan['variants']:
            unique.setdefault(signature(v),v)
        for v in unique.values():
            for qps in plan['calibration_qps']:
                for seed in plan['calibration_seeds']:
                    rows.append(case(v,'calibration',seed,len(rows)+1,calibration_qps=qps))
    elif a.stage=='technical':
        rows=[case(v,'traffic_cpu',7351,i+1) for i,v in enumerate(plan['variants'])]
    else:
        rows=plan['evaluation']
    for c in rows:c['planned']=len(rows)
    thresholds={v['id']:from_run(a.calibration,v,plan) for v in plan['variants']} if a.stage!='calibration' else {}
    # Verify all hashes of calibration evidence before touching hardware.
    for evidence in thresholds.values():
        if any(sha(path)!=digest for path,digest in evidence['sources'].items()):
            raise ValueError('Calibration evidence changed')
    with contextlib.ExitStack() as stack:
        for path in [ROOT/'xapian_experiment.lock',runtime/'acquisition.lock']:
            f=stack.enter_context(path.open('a'));fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        before=state();require_idle(before);asset_check();frozen=identities()
        if before['cpu_pmu_mux_interval_ms']!='4':raise ValueError('Unexpected PMU state')
        out=a.out.resolve()
        if out==runtime or runtime in out.parents:
            raise ValueError('Results must be outside runtime to avoid recursive source snapshots')
        out.mkdir(parents=True,exist_ok=False)
        write(out/'protocol.json',dict(stage=a.stage,plan_sha256=sha(a.plan),cases=rows,thresholds=thresholds,formula=plan['formula']))
        shutil.copyfile(a.plan,out/'plan.json')
        shutil.copytree(runtime,out/'source_snapshot',ignore=shutil.ignore_patterns('__pycache__','*.lock'))
        write(out/'state_before.json',before)
        spec=importlib.util.spec_from_file_location('owned_pmu',ROOT/'mixed_svm_v3_20261114/pmu.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        pmu=mod.PMUScope(out,1);completed=[];error=None;restored=False
        try:
            pmu.enter()
            for c in rows:
                require_idle(state())
                if identities()!=frozen:raise ValueError('Runtime identity changed')
                write(out/'progress.json',dict(running=c['id'],completed=len(completed),planned=len(rows)))
                print(f'[{len(completed)+1}/{len(rows)}] START {c["id"]}',flush=True)
                v=c['variant'];tau=thresholds[v['id']]['tau'] if thresholds else 1.
                result=run_case(out,c,parameters_for(parameters(),v),tau*v['tau_multiplier'],load_base(),frozen)
                completed.append(result)
                print(f'[{len(completed)}/{len(rows)}] END {c["id"]} {result["status"]}',flush=True)
                if result['status']!='passed':
                    raise RuntimeError('Technical failure retained; no automatic retry')
                if a.stage=='technical' and plan['family'] in ['learning','threshold']:
                    epochs=result['policy_parameters']['active_iie']['epochs']
                    if not any(len(e['fit'])==v['learning_n'] and e['candidate_tau'] is not None for e in epochs):
                        raise RuntimeError('Technical case did not complete the configured learning mechanism')
        except BaseException as exc:
            error=f'{type(exc).__name__}: {exc}';raise
        finally:
            try:
                pmu.restore();after=state();restored=after==before and identities()==frozen
                write(out/'final_state_audit.json',dict(passed=restored,after=after))
            finally:
                passed=restored and error is None and len(completed)==len(rows)
                write(out/'batch_summary.json',dict(passed=passed,completed=len(completed),planned=len(rows),error=error))
                write(out/'progress.json',dict(running=None,completed=len(completed),planned=len(rows),passed=passed))
                if a.stage=='technical':
                    write(out/'qualification.json',dict(passed=passed,plan_sha256=sha(a.plan),runtime=origin['derived']))
                print(f'BATCH {"SUCCESS" if passed else "FAILED"}: {out}',flush=True)
        if not restored:raise RuntimeError('Restoration check failed')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--runtime',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--stage',choices=['calibration','technical','evaluation'],required=True)
    p.add_argument('--calibration',type=Path);p.add_argument('--qualification',type=Path)
    p.add_argument('--execute',action='store_true');run(p.parse_args())
