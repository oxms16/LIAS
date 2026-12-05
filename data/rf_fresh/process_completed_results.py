"""Local independent array/metric checks and versioned fresh-D result tables."""
import csv
import hashlib
import json
import sys
from pathlib import Path
from statistics import mean,stdev

import numpy as np

HERE=Path(__file__).resolve().parent
RAW=HERE/'completed_raw_20261128'
JOB=RAW/'runs/Fresh_D36_20261128'
sys.path.insert(0,str(RAW/'candidate_source/vendor'))
from rf_inference import FrozenRF
APPS=['masstree','specjbb','login']
DISPLAY={'masstree':'Masstree','specjbb':'Specjbb','login':'Login','xapian':'Xapian','moses':'Moses','img-dnn':'Img-dnn'}
LABELS=['none','cpu','cache','memory']


def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,d):Path(p).write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def table(p,rows):
    with Path(p).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def metrics(truth,predicted):
    matrix=np.zeros((4,4),dtype=int);np.add.at(matrix,(truth,predicted),1)
    tp=np.diag(matrix);support=matrix.sum(1);positives=matrix.sum(0)
    recall=np.divide(tp,support,out=np.zeros(4),where=support>0)
    precision=np.divide(tp,positives,out=np.zeros(4),where=positives>0)
    f1=np.divide(2*recall*precision,recall+precision,out=np.zeros(4),where=(recall+precision)>0)
    return {'n':len(truth),'correct':int(tp.sum()),'accuracy':float(tp.sum()/len(truth)),
        'confusion':matrix.tolist(),'recall':recall.tolist(),'precision':precision.tolist(),
        'F1':f1.tolist(),'macro_F1':float(f1.mean()),'balanced_accuracy':float(recall.mean())}


def main():
    audit=read(HERE/'completion_verification.json');transfer=read(HERE/'full_raw_local_transfer_verification.json')
    assert audit['passed'] and transfer['passed']
    paired=read(JOB/'fresh_paired_RF_results.json')['applications']
    all_vectors={app:[] for app in APPS};all_truth={app:[] for app in APPS};all_old={app:[] for app in APPS};all_new={app:[] for app in APPS}
    run_rows=[];class_rows=[];predictions=[];comparison=[];arrays_checked=0
    for phase,n,seeds in [('technical',12,{7451}),('formal',36,{7401,7403,7405})]:
        mapping=read(JOB/phase/'completed_cases.json');assert len(mapping)==n
        for cid,relative in mapping.items():
            folder=JOB/phase/relative;s=read(folder/'summary.json');r=read(folder/'D_result.json')
            assert s['status']=='passed' and read(folder/'audit.json')['passed'] and r['passed']
            assert r['seed'] in seeds and r['ground_truth']==LABELS.index(r['external'])
            assert r['raw_summary_sha256']==sha(folder/'summary.json') and r['raw_audit_sha256']==sha(folder/'audit.json')
            app=r['application'];vectors=[v['input'] for v in r['samples']];truth=[r['ground_truth']]*30
            assert len(vectors)==30
            meta=read(RAW/'candidate_source/models'/app/'model_identity.json')
            assert r['feature_order']==meta['RF_features'] and r['model_sha256']==meta['model_sha256']
            assert sha(RAW/'candidate_source/models'/app/'RF_candidate.joblib')==meta['model_sha256']
            y,prob,_=FrozenRF(RAW/'candidate_source/models'/app/'rf_arrays.npz').infer(vectors)
            assert np.array_equal(y,[v['prediction'] for v in r['samples']])
            assert np.allclose(prob,[v['probabilities'] for v in r['samples']],atol=1e-12,rtol=1e-12)
            arrays_checked+=30
            if phase=='technical':continue
            old,_,_=FrozenRF(RAW/'historical_models'/app/'rf_arrays.npz').infer(vectors)
            historical=metrics(truth,old);adapted=metrics(truth,y)
            run_rows.append({'application':app,'case':cid,'seed':r['seed'],'external':r['external'],
                'n':30,'historical_correct':historical['correct'],'adapted_correct':adapted['correct'],
                'historical_accuracy':historical['accuracy'],'adapted_accuracy':adapted['accuracy'],
                'accuracy_gain_pp':100*(adapted['accuracy']-historical['accuracy']),
                'requests':s['requests'],'LC_P99_ms':s['pooled_p99_ms'],'monitor_valid_fraction':s['monitor_valid_fraction']})
            for item,p in zip(r['samples'],old):
                predictions.append({'application':app,'case':cid,'seed':r['seed'],'external':r['external'],
                    'stream_frame_id':item['stream_frame_id'],'ground_truth':r['ground_truth'],
                    'historical_prediction':int(p),'adapted_prediction':item['prediction']})
            all_vectors[app].extend(vectors);all_truth[app].extend(truth)
            all_old[app].extend(old.astype(int).tolist());all_new[app].extend(y.astype(int).tolist())
    assert arrays_checked==1440 and len(run_rows)==36 and len(predictions)==1080
    detailed={}
    for app in APPS:
        truth=all_truth[app];old=metrics(truth,all_old[app]);new=metrics(truth,all_new[app])
        assert np.bincount(truth,minlength=4).tolist()==[90]*4
        assert old['confusion']==paired[app]['historical']['confusion_matrix']
        assert new['confusion']==paired[app]['adapted']['confusion_matrix']
        for version,data in [('historical',old),('adapted',new)]:
            for key in ['accuracy','macro_F1','balanced_accuracy']:
                assert np.isclose(data[key],paired[app][version][key],atol=1e-14,rtol=1e-14)
        rows=[r for r in run_rows if r['application']==app]
        comparison.append({'application':app,'physical_runs':12,'n':360,
            'historical_correct':old['correct'],'adapted_correct':new['correct'],
            'historical_accuracy':old['accuracy'],'adapted_accuracy':new['accuracy'],
            'accuracy_gain_pp':100*(new['accuracy']-old['accuracy']),
            'historical_macro_F1':old['macro_F1'],'adapted_macro_F1':new['macro_F1'],
            'historical_balanced_accuracy':old['balanced_accuracy'],'adapted_balanced_accuracy':new['balanced_accuracy'],
            'adapted_per_run_accuracy_min':min(r['adapted_accuracy'] for r in rows),
            'adapted_per_run_accuracy_max':max(r['adapted_accuracy'] for r in rows)})
        detailed[app]={'historical':old,'adapted':new}
        for i,label in enumerate(LABELS):
            class_rows.append({'application':app,'class':label,'support':90,
                'historical_recall':old['recall'][i],'adapted_recall':new['recall'][i],
                'historical_precision':old['precision'][i],'adapted_precision':new['precision'][i],
                'historical_F1':old['F1'][i],'adapted_F1':new['F1'][i]})
    seed_rows=[]
    for app in APPS:
        for seed in (7401,7403,7405):
            group=[r for r in run_rows if r['application']==app and r['seed']==seed]
            assert len(group)==4 and {r['external'] for r in group}==set(LABELS)
            seed_rows.append({'application':app,'seed':seed,'physical_runs':4,'n':120,
                'historical_correct':sum(r['historical_correct'] for r in group),
                'adapted_correct':sum(r['adapted_correct'] for r in group),
                'historical_accuracy':sum(r['historical_correct'] for r in group)/120,
                'adapted_accuracy':sum(r['adapted_correct'] for r in group)/120})
        row=next(r for r in comparison if r['application']==app)
        values=[r for r in seed_rows if r['application']==app]
        assert np.isclose(mean(r['adapted_accuracy'] for r in values),row['adapted_accuracy'])
        row['adapted_seed_accuracy_sample_SD']=stdev(r['adapted_accuracy'] for r in values)
        row['historical_seed_accuracy_sample_SD']=stdev(r['historical_accuracy'] for r in values)
    table(HERE/'fresh_D36_comparison.csv',comparison);table(HERE/'fresh_D36_by_run.csv',run_rows)
    table(HERE/'fresh_D36_by_seed.csv',seed_rows)
    table(HERE/'fresh_D36_per_class.csv',class_rows);table(HERE/'fresh_D36_predictions_1080.csv',predictions)
    six=[]
    old_apps=read(HERE.parent/'rf_return_20261122/offline_validation_complete.json')['applications']
    for app in old_apps:
        d=app['primary'];six.append({'application':app['application'],'source':'existing_RF_validation_20261122',
            'physical_runs':app['physical_cases'],'n':d['n'],'correct':d['correct'],'accuracy':d['accuracy'],
            'macro_F1':sum(d['F1'])/4,'balanced_accuracy':sum(d['recall'])/4})
    for row in comparison:
        six.append({'application':row['application'],'source':'adapted_RF_fresh_D36_20261128','physical_runs':12,
            'n':360,'correct':row['adapted_correct'],'accuracy':row['adapted_accuracy'],
            'macro_F1':row['adapted_macro_F1'],'balanced_accuracy':row['adapted_balanced_accuracy']})
    table(HERE/'six_LC_D_versioned_summary.csv',six)
    errors=[p for p in predictions if p['adapted_prediction']!=p['ground_truth']]
    normal_cache=sum({p['ground_truth'],p['adapted_prediction']}=={0,2} for p in errors)
    result={'comparison':comparison,'metrics':detailed,'technical_runs_separate':12,'formal_runs':36,
        'formal_requests':sum(r['requests'] for r in run_rows),'fresh_inputs':1080,
        'remaining_errors':len(errors),'normal_cache_errors':normal_cache,'all_six_versioned':six,'by_seed':seed_rows,
        'scope':'Old/new RF paired on identical fresh physical runs; adjacent frames are not independent repetitions',
        'online_RF_adoption_and_F_retest_not_performed':True,'raw_transfer':transfer}
    save(HERE/'fresh_D36_processed_results.json',result)
    save(HERE/'local_metric_verification.json',{'passed':True,'new_arrays_checked_inputs':1440,
        'old_arrays_checked_fresh_inputs':1080,'all_36_run_metrics_and_3_app_metrics_reproduced':True,
        'original_sklearn_verified_on_server':True,'new_hardware_or_training_runs':False})
    lines=['# Fresh tests of adapted RF models','',
        'The experiment finished on 2026-11-28 at 18:59:44 Beijing time with exit code 0: 12/12 technical and 36/36 evaluation runs, without retries. Evaluation contains 16,992,008 measurement requests, 12 physical runs per application and 90 scored inputs per class, totaling 1080 fresh inputs. Models were frozen before testing; training, development, technical and evaluation runs use separate seeds.','',
        '## Original and adapted RF on the same fresh inputs','',
        '| Application | Original RF correct/total | Adapted RF correct/total | Original accuracy | Adapted accuracy | Change (pp) | Adapted macro-F1 |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for d in comparison:
        lines.append(f'| {DISPLAY[d["application"]]} | {d["historical_correct"]}/360 | {d["adapted_correct"]}/360 | {100*d["historical_accuracy"]:.2f}% | {100*d["adapted_accuracy"]:.2f}% | +{d["accuracy_gain_pp"]:.2f} | {d["adapted_macro_F1"]:.4f} |')
    lines += ['',
        'The original RF is also scored on these fresh inputs, so its scores differ from the Nov 24 D36 results. Paired comparisons use the table above. Earlier local scores of 100%/92.50%/87.22% were development replay scores; 98.89%/93.89%/82.78% are the adapted-model results on fresh evaluation runs.','',
        'Each application uses 120 training inputs from four technical runs with seed 7151, an RF with 100 trees and seed 42, and the original ten raw 1 s counters. Server sklearn 1.3-compatible weights were fitted once before fresh tests and match local 1.8 predictions on development data. Technical seed 7451 and evaluation seeds 7401/7403/7405 retain stress, resource, QPS, scoring-window and validity settings. Both RFs use identical inputs without relabeling, sample selection or accuracy-based retries.','',
        '## Per-class recall','',
        '| Application | Normal (original to adapted) | CPU | Cache | Memory |',
        '| --- | ---: | ---: | ---: | ---: |']
    for app,d in detailed.items():
        cells=[f'{100*d["historical"]["recall"][i]:.2f}%→{100*d["adapted"]["recall"][i]:.2f}%' for i in range(4)]
        lines.append('| '+DISPLAY[app]+' | '+' | '.join(cells)+' |')
    lines += ['',
        'The adapted RF correctly classifies all 90 CPU and 90 memory inputs for each application. Of 88 remaining errors, 87 confuse normal and cache conditions; the other is Specjbb cache classified as memory. Login misclassifies 22/90 normal inputs as cache and 40/90 cache inputs as normal: normal recall changes from 100% to 75.56%, and cache recall from 2.22% to 55.56%. Aggregate improvements do not imply improvement in every class.','',
        'Results vary by run: seed 7405 gives Login normal 14/30 and cache 0/30, and Specjbb cache 12/30. All run and seed results are retained. The by-seed CSV pools 120 inputs across four classes per seed. Sample SD describes variation across three seeds; 360 correlated frames are not independent experimental repetitions.','',
        '## Existing independent results for six applications with different evaluation sizes','',
        '| Application | Inputs | Accuracy | Result identity |','| --- | ---: | ---: | --- |']
    for d in six:
        lines.append(f'| {DISPLAY[d["application"]]} | {d["n"]} | {100*d["accuracy"]:.2f}% | {"Existing independent validation, Nov 22" if d["source"].startswith("existing") else "Fresh D36 with adapted RF"} |')
    lines += ['',
        'Existing Xapian results span multiple resource/request configurations; Moses and Img-dnn retain their independent runs. The other three applications use four conditions and three seeds under the original model configurations. These are not one common six-application matrix, and no pooled six-application accuracy is calculated.','',
        '## Audit and data','',
        'Raw perf, request-latency and fixed-window audits passed for 48 runs; original audit/D_result files are retained. Adapted RF predictions/probabilities on 1440 technical/evaluation inputs and original RF outputs on 1080 fresh evaluation inputs match the original sklearn environment. Local array inference and run/application statistics agree. Files, CPU/NUMA/memory/quota and CAT were restored, PMU multiplexing returned to 4 ms, and source/model identities were preserved.','',
        'All 2205 transferred files (894,907,714 uncompressed bytes) passed SHA verification. The 392,513,605-byte archive has SHA256 4fe61873cf0beff92999a21746f669112e6c96e2fe07a8b3e0c0cd9f3cca36d3. completed_raw_20261128 retains request latencies, raw perf, stress witnesses, configurations, source identities, training provenance and all model versions.','',
        'Tables: fresh_D36_comparison.csv, fresh_D36_by_run.csv, fresh_D36_by_seed.csv, fresh_D36_per_class.csv, fresh_D36_predictions_1080.csv and six_LC_D_versioned_summary.csv. Machine-readable summary: fresh_D36_processed_results.json. Verification: completion_verification.json, full_raw_local_transfer_verification.json and local_metric_verification.json.','',
        '## Versions and follow-up','',
        'This completes independent validation of adapted D weights. Existing models and D/F/real-BE results retain their identities. Integrating adapted weights into online monitoring requires checking the corresponding three applications in F. No new F or further tuning was started. Remaining work concerns normal/cache separation using independent training and fresh testing, rather than tuning on these evaluation inputs. Manuscript and figures were unchanged.']
    (HERE/'fresh_D36_results_20261128.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps({'comparison':comparison,'formal_requests':result['formal_requests'],
        'remaining_errors':len(errors),'normal_cache_errors':normal_cache,'local_checks_passed':True}))


if __name__=='__main__':main()
