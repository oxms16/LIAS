"""One fixed native IIE selection; freeze inputs before loading holdout traces."""
import datetime
import hashlib
import json
from pathlib import Path
import pickle
import sys
import numpy as np
import sklearn
from sklearn.cluster import AgglomerativeClustering
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import mutual_info_regression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix
from amd_detector_data import BASE, DATA, load_seed, matrices, read, sha

OUT = BASE/'detector_adaptation_20261206'/'iie_selection_v2_window_alignment'


def write(name, value):
    (OUT/name).write_text(json.dumps(value,indent=2)+'\n')


def main():
    OUT.mkdir(exist_ok=False)
    plan = read(DATA/'plan.json')
    events, train = load_seed(6481)
    raw, latency, windows, labels, counts = matrices(train)
    assert set(labels) == {0,1}, 'Both QoS window classes required; no single-class substitute'
    usable = np.flatnonzero(raw.std(axis=0) > 0)
    assert len(usable) >= 20
    means = raw[:,usable].mean(axis=0)
    scales = raw[:,usable].std(axis=0)
    Z = (raw[:,usable]-means)/scales
    mi = mutual_info_regression(Z,latency,n_neighbors=3,random_state=42)
    # Standardize each derived window statistic using training data only.
    W = windows[:,usable,:].reshape(len(labels),-1)
    w_mean, w_scale = W.mean(axis=0), W.std(axis=0)
    w_scale[w_scale==0] = 1.
    W = (W-w_mean)/w_scale
    forest = RandomForestClassifier(n_estimators=100,random_state=42,n_jobs=1,class_weight=None)
    forest.fit(W,labels)
    importance = forest.feature_importances_.reshape(len(usable),5).sum(axis=1)
    order_mi = sorted(range(len(usable)),key=lambda i:(-mi[i],events[usable[i]]))
    order_rf = sorted(range(len(usable)),key=lambda i:(-importance[i],events[usable[i]]))
    candidate = sorted(set(order_mi[:20]) & set(order_rf[:20]))
    assert len(candidate) >= 10, 'Intersection too small; do not expand after seeing data'
    corr = np.corrcoef(Z[:,candidate],rowvar=False)
    distance = np.clip(1-np.abs(corr),0,1)
    np.fill_diagonal(distance,0)
    groups = AgglomerativeClustering(n_clusters=10,metric='precomputed',linkage='average').fit_predict(distance)
    selected = [min((candidate[j] for j in range(len(candidate)) if groups[j]==g),
                    key=lambda i:(-importance[i],events[usable[i]])) for g in range(10)]
    selected.sort(key=lambda i:(-importance[i],events[usable[i]]))
    features = [events[usable[i]] for i in selected]
    protocol = dict(training_seed=6481,holdout_seed=6482,formal_evaluation_used=False,
                    recipe='MI top20 AND window RF importance top20; average-linkage 1-|corr| clusters10; highest importance representative',
                    window_statistics=['mean','variance','P25','P50','P75'],
                    percentiles_source='Reuse login_selection.py existing25/50/75 statistics',
                    window_label=plan['window_label'],parameters=plan['selection_parameters'],
                    note='Window RF is an offline IIE selector; existing online pressure RF is unchanged',
                    normalization='Training Z-score; counters raw rates for deployed IIE; zero-variance counters excluded',
                    MI_resolution='Mean of each counter over five complete PC frames vs pooled request P99 over five complete latency periods',
                    alignment='One-to-one five-frame/five-period windows; >=80% overlap of larger span and <=0.5s centre offset; no fractional PC or request imputation',
                    preprocessing_revision='v1 stopped before model fit: strict1s joins retained zero frames for q600; v2 aligns full5s windows before fitting; no holdout-driven changes',
                    overlap='Five-second windows overlap within each physical run; split is by complete arrival-seed runs',
                    source_hashes={p.name:sha(p) for p in (Path(__file__),BASE/'amd_detector_data.py',DATA/'plan.json',DATA/'batch_qualification.json')},
                    software=dict(numpy=np.__version__,sklearn=sklearn.__version__))
    write('selection_protocol.json',protocol)
    frozen = dict(features=features,training_windows=len(labels),training_class_counts=np.bincount(labels,minlength=2).tolist(),
                  training_frames=len(raw),training_case_windows=counts,
                  MI_ranking=[dict(event=events[usable[i]],score=float(mi[i])) for i in order_mi],
                  importance_ranking=[dict(event=events[usable[i]],score=float(importance[i])) for i in order_rf],
                  intersection=[events[usable[i]] for i in candidate],
                  clusters={events[usable[i]]:int(groups[j]) for j,i in enumerate(candidate)},
                  dropped_constant_events=[e for i,e in enumerate(events) if i not in usable],
                  protocol_sha256=sha(OUT/'selection_protocol.json'),
                  frozen_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),holdout_raw_loaded=False)
    write('frozen_features.json',frozen)
    (OUT/'window_selector.pkl').write_bytes(pickle.dumps(dict(model=forest,means=w_mean,scales=w_scale,usable=usable)))
    identity = sha(OUT/'frozen_features.json')
    # Holdout extraction starts strictly after the immutable selection is written.
    events2, test = load_seed(6482)
    assert events2 == events
    _,_,heldout,truth,test_counts = matrices(test)
    Xt = (heldout[:,usable,:].reshape(len(truth),-1)-w_mean)/w_scale
    predicted = forest.predict(Xt)
    assert sha(OUT/'frozen_features.json') == identity
    evaluation = dict(frozen_features_sha256=identity,holdout_seed=6482,windows=len(truth),
                      class_counts=np.bincount(truth,minlength=2).tolist(),
                      accuracy=float(accuracy_score(truth,predicted)),
                      balanced_accuracy=float(balanced_accuracy_score(truth,predicted)),
                      confusion_matrix=confusion_matrix(truth,predicted,labels=[0,1]).tolist(),
                      physical_run_windows=test_counts,
                      interpretation='Offline window-selector check on heldout request seed; not online IIE alarm accuracy or pressure RF accuracy',
                      refit_after_holdout=False)
    write('holdout_window_selector.json',evaluation)
    print(json.dumps(dict(features=features,identity=identity,train_windows=len(labels),
                         holdout_windows=len(truth),holdout_selector_accuracy=evaluation['accuracy']),indent=2))


if __name__ == '__main__':
    main()
