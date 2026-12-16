import hashlib,json,pickle,py_compile,shutil,sys,time
from pathlib import Path
import numpy as np
from sklearn.ensemble import RandomForestClassifier
BASE=Path(__file__).resolve().parent;OLD=BASE.parent/'amd16_pmu_tau_20261215';NATIVE=BASE.parent/'amd_portability_20261205/native_formal9_20261206_v2'
for n in ('topology.json','task_cpu.py','usage_wrapper','usage_wrapper.c','fm_metrics_wrapper','fm_metrics.c','native_perf.py','event_pool.json','sensor_definitions.json','signals_live.py','moving_signals.py'):
    shutil.copyfile(OLD/n,BASE/n)
for n in ('controller.py','detector_bank.py','auxiliary_source.py','sampling.py','rf_inference.py'):shutil.copyfile(NATIVE/n,BASE/n)
s=(BASE/'controller.py').read_text().replace("self.mode in ['I','C']","self.mode in ['B','I','C']")
needle="        out.update(to_cores=min(";assert needle in s;s=s.replace(needle,"        cpu=2 if cpu else 0\n"+needle)
(BASE/'controller.py').write_text(s)
features=json.loads((BASE.parent/'amd16_rf_data_20261215/rf_features.json').read_text())['features']
rows=json.loads((BASE.parent/'amd16_rf_paired_20261215/analysis/phase_vectors.json').read_text());X=np.asarray([r['relative'] for r in rows]);y=np.asarray([r['label'] for r in rows]);count=np.bincount(y,minlength=4)
if not (BASE/'model_arrays.npz').exists():
    model=RandomForestClassifier(n_estimators=100,random_state=42,n_jobs=1).fit(X,y,sample_weight=[len(y)/(4*count[v]) for v in y])
    sys.path.insert(0,str(NATIVE));from rf_inference import export_forest
    export_forest(model,BASE/'model_arrays.npz');(BASE/'model.pkl').write_bytes(pickle.dumps(model))
    (BASE/'model_identity.json').write_text(json.dumps(dict(features=features,training_rows=len(rows),seeds=[6741,6742],fit_calls=1,preprocessing='abs(rate-mu_RF)/mu_RF, zero reference maps0',reference='First20 valid same-process normal ROI frames, fixed for RF only',independent_validation_passed=False,user_requested_direct_effect_evaluation=True),indent=2)+'\n')
cases=[]
for mode in ('S','B','I','C'):cases.append(dict(name=f'technical_{mode}_s6809',mode=mode,seed=6809,formal=False,duration=120))
for seed,order in ((6801,'SBIC'),(6802,'BICS'),(6803,'ICSB')):
    for mode in order:cases.append(dict(name=f'formal_{mode}_s{seed}',mode=mode,seed=seed,formal=True,duration=600))
for c in cases:c.update(qps=3600,cores=8,ways=8,threads=16,interval_ms=1000,high_qps=8100,measure_seconds=c['duration'],expected_records=3600*65+8100*(c['duration']-65),seed=c['seed'],role='effect')
plan=json.loads((OLD/'plan.json').read_text());plan.update(role='Direct experimental16-core S/EIE-only/IIE-only/Lias effect evaluation',cases=cases,case_count=len(cases),BE_enabled=True,BE_start_ROI_seconds=45,QPS_switch_ROI_seconds=65,nominal_formal_seconds=600,formal_cases=12,technical_cases=4,initial_tau=json.loads((OLD/'calibration.json').read_text())['tau'],RF_accuracy_gate=False,features=features,source_attempt='amd16_rf_paired_20261215',BE_scope='Four OMP2 FM workers continuously replenished from45sROI toLC exit; completed and right-censored jobs retained. Whole-job rates and finite-window completions reported separately; phase completion rates are boundary-sensitive.')
(BASE/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
s=(OLD/'prerun.py').read_text().replace('from native_perf import Session','from native_perf import Session\nfrom live import Live')
def rep(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
rep("    out=BASE/'runs';", "    assert not list(CG.glob('lias_amd16_*')), 'Another owned AMD16 batch is active'\n    out=BASE/'runs';")
rep("        save(out/'BE_supply_not_applicable.json',dict(BE_enabled=False,reason=plan['BE_scope']))",'')
rep("            threads=case['threads'];qps=case['qps'];cores=case['cores'];ways=case['ways']", "            threads=case['threads'];qps=case['qps'];cores=case['cores'];ways=case['ways'];result['formal_started']=case['formal'];BE_start=None;switched=False;job_offset=len(completed)")
s=s.replace("qps*case['measure_seconds']","case['expected_records']")
rep("            pc_session=Session(folder,'main',0,events,tids,begin,case['interval_ms'])",'''            def apply(n,w):
                nonlocal allocation
                allocation=configure(n,w)
                assert all(os.sched_getaffinity(tid)==set(allocation['lc_cpus']) for tid in tids)
                return allocation
            pc_session=Live(folder,tids,begin,case,apply,read(BASE/'sensor_definitions.json'),plan['features'],events,BASE/'model_arrays.npz',plan['initial_tau'])''')
rep("assert time.monotonic()-begin<180","assert time.monotonic()-begin<1500")
rep('                feed();time.sleep(.2);now=time.monotonic()', '''                if roi is not None:
                    if time.monotonic()-roi>=45 and BE_start is None:BE_start=time.monotonic()
                    if time.monotonic()-roi>=65 and not switched:(folder/'RPS_NOW').write_text(str(case['high_qps'])+'\\n');switched=True
                if BE_start is not None:feed()
                time.sleep(.2);now=time.monotonic()''')
rep('                if now-last[0]>=1:', '                pc_session.tick(roi)\n                if now-last[0]>=1:')
rep("BE_actual_cores=(be_cpu-last[2])/dt)","BE_actual_cores=(be_cpu-last[2])/dt,allocated_LC_cores=pc_session.cores,allocated_BE_cores=16-pc_session.cores,LC_ways=pc_session.ways)")
rep('            frames=pc_session.stop()', '''            frames=pc_session.stop()
            feed(False);BE_end=time.monotonic();censored=len(jobs)
            kill_owned(be_cg,user.pw_uid)
            for item in jobs:item['process'].wait(timeout=5);item['handle'].close()
            jobs.clear()
            be_record=dict(start_monotonic=BE_start,end_monotonic=BE_end,completed_jobs=completed[job_offset:],right_censored_jobs=censored,
                completed_transactions_per_supply_second=len(completed[job_offset:])*250000/(BE_end-BE_start) if BE_start else None,
                full_job_throughputs=[250000/j['metrics']['wall_seconds'] for j in completed[job_offset:]])
            save(folder/'BE_results.json',be_record)''')
rep('role=case[\'role\'],PC_qualification=pc_check,',"role=case['role'],mode=case['mode'],formal=case['formal'],BE=be_record,PC_qualification=pc_check,")
rep('BE_enabled=False,formal_started=False,RF_training_started=False,tau_candidate_created=False)', 'BE_enabled=True,formal_started=True,RF_training_started=False,tau_candidate_created=False)')
(BASE/'prerun.py').write_text(s)
for n in ('start.sh','run_logged.sh'):
    text=(OLD/n).read_text().replace('lias_amd16_pmu_tau_20261215','lias_amd16_effect_20261215').replace('lias_amd16_pmu_tau','lias_amd16_effect')
    text=text.replace('export LC_ALL=C','export LC_ALL=C\nexport PYTHONPATH=/home/anbang/lias_amd_portability_20261205/tools/numpy_2_2_6')
    if n=='run_logged.sh':text=text[:text.index('python3 -u "$base/calibrate.py"')]+"echo 'EFFECT BATCH EXIT 0'\n"
    (BASE/n).write_bytes(text.encode())
for f in BASE.glob('*.py'):py_compile.compile(str(f),doraise=True)
(BASE/'manifest.json').write_text(json.dumps({f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in BASE.iterdir() if f.is_file() and f.name!='manifest.json'},indent=2)+'\n')
print('Prepared technical4 then formal12, no RF accuracy gate')
