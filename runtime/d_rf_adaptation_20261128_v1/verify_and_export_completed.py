"""Verify completed D36 against raw data and both original forests; sidecars only."""
import csv
import fcntl
import hashlib
import json
import subprocess
import sys
import tarfile
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT/'candidate_source'
JOB=ROOT/'runs/Fresh_D36_20261128'
OUT=ROOT/'completion_review_20261128'
sys.path.insert(0,str(SOURCE));sys.path.insert(1,str(ROOT))
import numpy as np
import joblib
import audit
import d_recognition_retest as dr
from common import read,save,sha,command,inspect,verify_vendor
from run import idle,source_identity
from rf_inference import FrozenRF


def stream_sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):h.update(block)
    return h.hexdigest()


def main():
    OUT.mkdir(exist_ok=False);(OUT/'reaudits').mkdir()
    with Path('/home/zhaoanbang/lias_revision/xapian_experiment.lock').open('a+') as lease:
        fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB);idle()
        assert read(ROOT/'queue_status.json')['state']=='complete'
        assert (ROOT/'queue_driver.exit').read_text().strip()=='0'
        assert read(JOB/'status.json')['state']=='complete'
        for name,digest in read(ROOT/'fresh_execution_identity.json')['files'].items():assert sha(ROOT/name)==digest,name
        for name,digest in read(ROOT/'native_models_frozen.json')['files'].items():assert sha(ROOT/name)==digest,name
        verify_vendor();frozen=source_identity();identity=dr.identity(SOURCE)
        q=read(JOB/'technical/technical_qualification.json');assert q['passed'] and q['source_identity']==identity
        apps=read(SOURCE/'applications.json');models={};history={};train_cases=set()
        for app in dr.APPS:
            models[app]=joblib.load(SOURCE/'models'/app/'RF_candidate.joblib')
            history[app]=joblib.load(ROOT/'historical_models'/app/'RF_candidate.joblib')
            meta=read(SOURCE/'models'/app/'model_identity.json')
            assert meta['training_rows']==120 and meta['training_class_counts']==[30]*4
            assert {x['seed'] for x in meta['training_sources']}=={7151}
            assert meta['RF_features']==read(ROOT/'historical_models'/app/'model_identity.json')['RF_features']
            train_cases.update(x['case'] for x in meta['training_sources'])
        ledger=[];formal=[];checked_inputs=0
        for phase,n,seeds in [('technical',12,{7451}),('formal',36,{7401,7403,7405})]:
            base=JOB/phase;mapping=read(base/'completed_cases.json');exit_info=read(base/'exit.json')
            assert len(mapping)==n and len(set(mapping))==n
            assert exit_info['complete'] and exit_info['pmu_restored'] and exit_info['failure'] is None
            failed=base/'failed_attempts.json';assert not failed.exists() or not read(failed)
            assert read(base/'resolved_plan.json')['source_identity']==identity
            for cid,relative in mapping.items():
                assert not Path(relative).is_absolute() and '..' not in Path(relative).parts
                folder=base/relative;s=read(folder/'summary.json');c=s['case']
                assert c['id']==cid and cid not in train_cases and c['seed'] in seeds
                assert s['status']=='passed' and all(s['checks'].values())
                assert read(folder/'source_identity.json')==frozen
                assert read(folder/'restoration.json')['passed'] and not read(folder/'restoration.json')['cleanup_errors']
                assert read(folder/'pressure_restoration.json')['passed']
                assert not read(folder/'actions.json') and not read(folder/'RF_results.json')
                original_audit=read(folder/'audit.json')
                with patch('audit.save',side_effect=lambda unused,value:save(OUT/'reaudits'/(cid+'.audit.json'),value)):
                    recomputed=audit.audit_case(folder)
                assert recomputed==original_audit
                old=read(folder/'D_result.json')
                with patch.object(dr,'save',side_effect=lambda unused,value:save(OUT/'reaudits'/(cid+'.D_result.json'),value)):
                    rescored=dr.score_case(SOURCE,folder)
                assert rescored==old and old['original_sklearn_equivalent'] and old['scored_inputs']==30
                assert len({v['stream_frame_id'] for v in old['samples']})==30
                checked_inputs+=30
                row={'phase':phase,'case':cid,'application':c['application'],'external':c['external'],
                    'seed':c['seed'],'requests':s['requests'],'folder':str(folder),'raw_audit_sha256':sha(folder/'audit.json'),
                    'summary_sha256':sha(folder/'summary.json'),'raw_latency_sha256':sha(folder/'captured/lats.bin'),
                    'model_sha256':old['model_sha256'],'scored_inputs':30,'restored':True}
                ledger.append(row)
                if phase=='formal':formal.append((folder,old))
        assert checked_inputs==1440 and len(formal)==36
        actual={};run_rows=[];class_rows=[];input_rows=[]
        for app in ['masstree','specjbb','login']:
            results=[r for _,r in formal if r['application']==app]
            assert len(results)==12
            vectors=[s['input'] for r in results for s in r['samples']]
            truth=[r['ground_truth'] for r in results for _ in r['samples']]
            adapted=[s['prediction'] for r in results for s in r['samples']]
            old,prob,_=FrozenRF(ROOT/'historical_models'/app/'rf_arrays.npz').infer(vectors)
            assert np.array_equal(old,history[app].predict(vectors))
            assert np.allclose(prob,history[app].predict_proba(vectors),atol=1e-12,rtol=1e-12)
            old_meta=read(ROOT/'historical_models'/app/'model_identity.json')
            assert sha(ROOT/'historical_models'/app/'RF_candidate.joblib')==old_meta['model_sha256']
            records=[];pos=0
            for r in results:
                yp=old[pos:pos+30].astype(int).tolist();yt=[r['ground_truth']]*30
                records.append({'case':r['case'],'historical':dr.metrics(yt,yp),'adapted':r['metrics']})
                run_rows.append({'application':app,'case':r['case'],'seed':r['seed'],'external':r['external'],
                    'n':30,'historical_correct':sum(v==r['ground_truth'] for v in yp),
                    'adapted_correct':sum(s['prediction']==r['ground_truth'] for s in r['samples']),
                    'historical_accuracy':records[-1]['historical']['accuracy'],'adapted_accuracy':records[-1]['adapted']['accuracy']})
                for i,s in enumerate(r['samples']):
                    input_rows.append({'application':app,'case':r['case'],'seed':r['seed'],'external':r['external'],
                        'stream_frame_id':s['stream_frame_id'],'ground_truth':r['ground_truth'],
                        'historical_prediction':yp[i],'adapted_prediction':s['prediction']})
                pos+=30
            actual[app]={'historical':dr.metrics(truth,old.astype(int).tolist()),'adapted':dr.metrics(truth,adapted),
                'comparison_scope':'Exactly the same fresh physical inputs, GT and fixed windows','per_run':records}
            assert actual[app]==read(JOB/'fresh_paired_RF_results.json')['applications'][app]
            for k,label in enumerate(dr.LABELS):
                class_rows.append({'application':app,'class':label,'support':90,
                    'historical_recall':actual[app]['historical']['per_class'][k]['recall'],
                    'adapted_recall':actual[app]['adapted']['per_class'][k]['recall'],
                    'historical_precision':actual[app]['historical']['per_class'][k]['precision'],
                    'adapted_precision':actual[app]['adapted']['per_class'][k]['precision']})
        save(OUT/'paired_results_recomputed.json',{'applications':actual,'formal_runs':36,'physical_inputs':1080})
        for name,rows in [('all_48_ledger.csv',ledger),('formal_36_by_run.csv',run_rows),
                          ('formal_1080_predictions.csv',input_rows),('per_class_metrics.csv',class_rows)]:
            with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        idle();cat=command(['sudo','-n','pqos','--iface=os','-s']);resources={}
        for app in dr.APPS:
            folder=[p for p,r in formal if r['application']==app][-1]
            original=read(folder/'original_resources.json');current=inspect(app)
            for k in ['CpusetCpus','CpusetMems','Memory','MemorySwap','CpuQuota']:
                assert current['HostConfig'][k]==original['container']['HostConfig'][k],(app,k)
            assert cat==original['CAT']
            hashes={}
            for name,existed in original['files_existed'].items():
                remote=apps[app]['root']+'/'+name
                if existed:
                    digest=command(['docker','exec',app,'sha256sum',remote]).split()[0]
                    assert digest==sha(folder/'original'/name);hashes[name]=digest
                else:
                    assert subprocess.run(['docker','exec',app,'test','-f',remote]).returncode==1
                    hashes[name]='absent_as_original'
            resources[app]={'CPU_NUMA_memory_quota_match':True,'CAT_match':True,'files':hashes}
        assert Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()=='4'
        assert not command(['docker','ps','-aq','--filter','label=lias.typed_pressure']).strip()
        proof={'passed':True,'observed_utc':datetime.now(timezone.utc).isoformat(),'formal_runs':36,'technical_runs':12,
            'formal_requests':sum(r['requests'] for r in ledger if r['phase']=='formal'),
            'technical_requests':sum(r['requests'] for r in ledger if r['phase']=='technical'),
            'native_original_sklearn_inputs_checked':1440,'historical_original_sklearn_fresh_inputs_checked':1080,
            'raw_audits_and_fixed_windows_recomputed':48,'original_records_unchanged':True,
            'final_resource_and_file_checks':resources,'PMU_restored_ms':4,'failed_attempts':0,
            'no_training_or_benchmark_rerun':True,'train_and_fresh_physical_runs_disjoint':True,
            'source_and_model_identity_unchanged':True}
        save(OUT/'verification.json',proof)
    exports=ROOT/'exports';exports.mkdir(exist_ok=True)
    archive=exports/'D36_adapted_full_raw_20261128.tar.gz';assert not archive.exists()
    files=sorted(p for p in ROOT.rglob('*') if p.is_file() and 'exports' not in p.relative_to(ROOT).parts
        and '__pycache__' not in p.parts and p.suffix!='.pyc')
    manifest={'server_root':str(ROOT),'files':{p.relative_to(ROOT).as_posix():{'bytes':p.stat().st_size,
        'sha256':stream_sha(p)} for p in files},'total_files':len(files),'total_bytes':sum(p.stat().st_size for p in files),
        'scope':'All fresh D48 raw data, source, native/historical/local candidate model identities and immutable review sidecars'}
    mpath=exports/'D36_adapted_full_raw_20261128_manifest.json';save(mpath,manifest)
    with tarfile.open(archive,'w:gz',compresslevel=3) as t:
        for p in files:t.add(p,arcname=p.relative_to(ROOT).as_posix(),recursive=False)
        t.add(mpath,arcname='export_manifest.json')
    receipt={'archive':str(archive),'archive_bytes':archive.stat().st_size,'archive_sha256':stream_sha(archive),
        'total_files':len(files),'total_bytes':manifest['total_bytes'],'verification':proof}
    save(exports/'D36_adapted_export_receipt.json',receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k!='verification'}))


if __name__=='__main__':main()
