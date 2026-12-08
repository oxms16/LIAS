"""One prospective AMD RF fit, with immutable selection before holdout scoring.

No server commands, hardware load, parameter search or detector changes.
"""
import datetime
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import pickle
import sys

import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score,balanced_accuracy_score,confusion_matrix,f1_score,recall_score

HERE=Path(__file__).resolve().parent
OUT=HERE/'offline_rf_20261206_v2'
read=lambda path:json.loads(path.read_text())
sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()


def write(name,data):
    (OUT/name).write_text(json.dumps(data,indent=2)+'\n')


def extract(seed,events):
    records=[];sources={};case_counts={}
    eligibility={r['name']:r for r in read(HERE/'profile_development_qualification_v2.json')['accepted_cases']}
    for row in read(HERE/'profile_plan.json')['cases']:
        if row['phase']!='development' or row['seed']!=seed:continue
        folder=HERE/'runs'/row['name']
        spec=read(folder/'spec.json');result=read(folder/'result.json');reports=read(folder/'reports.json')
        assert spec['perf_events']==events and result['owned_processes_exited']
        accepted=eligibility[row['name']];assert accepted['accepted']
        assert all(sha(folder/name)==digest for name,digest in accepted['raw_hashes'].items())
        markers={m['kind']:m for m in result['pressure']['events']}
        if row['pressure']=='none':
            low,high=reports[0]['observed_seconds']+2,math.inf
        else:
            low=markers['workers_ready']['seconds']+2
            high=markers['stop_requested']['seconds']-2
        frames={}
        for line in (folder/'perf.csv').read_text().splitlines():
            parts=line.split(';')
            if len(parts)<6:continue
            try:end=float(parts[0])
            except ValueError:continue
            event=parts[3].strip()
            if event not in events:continue
            try:
                value=float(parts[1]);percent=float(parts[5])
                if parts[2].strip()=='msec':value*=1e6
                elif parts[2].strip()=='usec':value*=1e3
                assert math.isfinite(value) and value>=0 and percent>=10
            except (ValueError,AssertionError):value=None
            assert event not in frames.setdefault(end,{})
            frames[end][event]=value
        previous=0.;kept=[]
        # Parent-side perf launch timestamp; two-second margins exclude transitions.
        offset=result['perf_launch_return_seconds']
        for end,items in sorted(frames.items()):
            duration=end-previous;begin=previous;previous=end
            if not .8<=duration<=1.5 or begin+offset<low or end+offset>high:continue
            if set(items)!=set(events) or any(v is None for v in items.values()):continue
            kept.append(dict(case=row['name'],seed=seed,cores=row['cores'],ways=row['ways'],qps=row['qps'],
                             pressure=row['pressure'],label={'none':0,'cpu':1,'cache':2,'memory':3}[row['pressure']],
                             begin_seconds=begin+offset,end_seconds=end+offset,duration_seconds=duration,
                             x=[items[e] for e in events]))
        assert kept,'No eligible samples in '+row['name']
        records.extend(kept);case_counts[row['name']]=len(kept)
        for name in ('spec.json','result.json','reports.json','perf.csv'):
            sources[str((folder/name).relative_to(HERE))]=sha(folder/name)
    assert len(case_counts)==16
    return records,sources,case_counts


def main():
    assert read(HERE/'profile_development_qualification_v2.json')['passed']
    OUT.mkdir(exist_ok=False)
    protocol=dict(role='AMD RF development candidate, not EIE/IIE/A selection or closed-loop qualification',
        training_and_feature_selection_seed=6462,heldout_seed=6472,features_selected=10,
        label_rule='Known generator conditions, not pure bottleneck identification',
        input='perf scaled counts per complete nominal-one-second process interval; clock units converted to ns; no second running-ratio scaling',
        eligibility='All events numeric/nonnegative, runtime >=10%; full .8-1.5s interval; two-second margins after ROI-first-report or pressure-ready and before stop',
        balance='Training only: same number per physical run, the minimum eligible count among training runs; uniformly spaced chronological indices',
        selection='One 100-tree RF importance ranking on balanced 6462 data; exclude exact train-constant columns; deterministic feature-name tie break; top10',
        final_fit='One 100-tree RF on those 10 columns and the same balanced 6462 data',
        parameters=dict(n_estimators=100,random_state=42,n_jobs=1,max_features='sqrt',class_weight=None),
        holdout_rule='Read 6472 feature vectors only after model/feature identity frozen; all eligible validation frames retained; no tuning/refit after scoring',
        accuracy_gate='No numerical acceptance threshold invented; report frame and equally weighted physical-run metrics and class recalls',
        sklearn=sklearn.__version__,numpy=np.__version__,source_sha256=sha(Path(__file__)),
        acquisition_version='explicit all-thread collector v2; independent per-run CPU scope gate',
        corpus_qualification_sha256=sha(HERE/'profile_development_qualification_v2.json'),
        record_boundary='Actual records retained; source-derived +/-9 rule independently reviewed, no fabrication')
    write('protocol.json',protocol)
    events=read(HERE/'profile_event_pool.json')['events']
    train,sources,counts=extract(6462,events)
    cap=min(counts.values());assert cap>=8
    balanced=[]
    for case in sorted(counts):
        candidates=[r for r in train if r['case']==case]
        indices=np.linspace(0,len(candidates)-1,cap,dtype=int)
        assert len(set(indices.tolist()))==cap
        balanced.extend(candidates[i] for i in indices)
    X=np.asarray([r['x'] for r in balanced],dtype=np.float64)
    y=np.asarray([r['label'] for r in balanced],dtype=np.int64)
    assert np.unique(y,return_counts=True)[1].tolist()==[4*cap]*4
    varying=np.flatnonzero(np.ptp(X,axis=0)>0)
    assert len(varying)>=10
    selector=RandomForestClassifier(**protocol['parameters'])
    selector.fit(X[:,varying],y)
    ranked=sorted(zip(varying.tolist(),selector.feature_importances_.tolist()),key=lambda pair:(-pair[1],events[pair[0]]))
    selected=[i for i,importance in ranked[:10]]
    final=RandomForestClassifier(**protocol['parameters'])
    final.fit(X[:,selected],y)
    helper=HERE.parents[1]/'moving_ref_rf_bic_20261123/rf_inference.py'
    module_spec=importlib.util.spec_from_file_location('amd_existing_forest_export',helper)
    module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
    module.export_forest(final,OUT/'model_arrays.npz')
    with (OUT/'model.pkl').open('wb') as f:pickle.dump(final,f,protocol=pickle.HIGHEST_PROTOCOL)
    write('training_sources.json',sources);write('training_rows.json',balanced)
    identity=dict(status='FROZEN_BEFORE_HOLDOUT_VECTOR_EXTRACTION',utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  features=[events[i] for i in selected],source_pool=events,classes=[0,1,2,3],
                  training_run_count=16,training_rows=len(balanced),samples_per_run=cap,
                  training_class_counts=np.bincount(y,minlength=4).tolist(),training_eligible_counts=counts,
                  selection_importances=[dict(event=events[i],importance=v) for i,v in ranked],
                  final_parameters=final.get_params(),fit_calls=2,hyperparameter_search=False,
                  model_sha256=sha(OUT/'model.pkl'),array_sha256=sha(OUT/'model_arrays.npz'),
                  protocol_sha256=sha(OUT/'protocol.json'),training_sources_sha256=sha(OUT/'training_sources.json'),
                  training_rows_sha256=sha(OUT/'training_rows.json'),portable_helper_sha256=sha(helper))
    write('model_identity.json',identity)
    frozen_identity_sha=sha(OUT/'model_identity.json')
    print('MODEL AND FEATURES FROZEN; extracting independent validation vectors next',flush=True)
    validation,validation_sources,val_counts=extract(6472,events)
    V=np.asarray([r['x'] for r in validation],dtype=np.float64)[:,selected]
    truth=np.asarray([r['label'] for r in validation],dtype=np.int64)
    predicted=final.predict(V);probability=final.predict_proba(V)
    portable=module.FrozenRF(OUT/'model_arrays.npz')
    exported_labels,exported_probability,votes=portable.infer(V)
    assert np.array_equal(predicted,exported_labels)
    parity=float(np.max(np.abs(probability-exported_probability)))
    assert parity<1e-12
    per_run=[]
    for case in sorted(val_counts):
        mask=np.asarray([r['case']==case for r in validation])
        per_run.append(dict(case=case,frames=int(mask.sum()),correct=int((truth[mask]==predicted[mask]).sum()),
                            accuracy=float(accuracy_score(truth[mask],predicted[mask])),label=int(truth[mask][0])))
    result=dict(model_identity_sha256=frozen_identity_sha,heldout_seed=6472,
                independent_runs=16,frames=len(truth),correct=int((predicted==truth).sum()),
                accuracy=float(accuracy_score(truth,predicted)),balanced_accuracy=float(balanced_accuracy_score(truth,predicted)),
                macro_f1=float(f1_score(truth,predicted,labels=[0,1,2,3],average='macro',zero_division=0)),
                class_order=['none','cpu','cache','memory'],class_support=np.bincount(truth,minlength=4).tolist(),
                class_recall=recall_score(truth,predicted,labels=[0,1,2,3],average=None,zero_division=0).tolist(),
                confusion_matrix=confusion_matrix(truth,predicted,labels=[0,1,2,3]).tolist(),
                mean_physical_run_accuracy=float(np.mean([r['accuracy'] for r in per_run])),per_run=per_run,
                export_predictions_equal=True,maximum_export_probability_error=parity,
                refit_after_validation=False,online_deployed=False,formal_evaluation_started=False,
                scope='One heldout arrival-seed block of known configurations/generators, not new applications, unseen query distributions or closed-loop QoS')
    write('validation_sources.json',validation_sources);write('validation_rows.json',validation)
    write('validation_results.json',result)
    assert sha(OUT/'model_identity.json')==frozen_identity_sha
    assert sha(OUT/'model.pkl')==identity['model_sha256'] and sha(OUT/'model_arrays.npz')==identity['array_sha256']
    print(json.dumps({k:v for k,v in result.items() if k!='per_run'},indent=2))


if __name__=='__main__':main()
