"""Replay existing counter-only signals with frozen AMD IIE inputs."""
from collections import deque
import json
import math
from pathlib import Path
import sys
import numpy as np
from amd_detector_data import BASE, DATA, load_seed, read, sha

RUNTIME = BASE.parent/'public_no_latency_20261205/repository/runtime/moving_ref_rf_bic_20261123'
sys.path.insert(0,str(RUNTIME))
from signals_live import Signals

SELECTION = BASE/'detector_adaptation_20261206/iie_selection_v2_window_alignment'
OUT = BASE/'detector_adaptation_20261206/calibration_v1'


def write(name,value):
    (OUT/name).write_text(json.dumps(value,indent=2)+'\n')


def replay(case,events,eie,iie):
    signals = Signals(eie,iie,20,20,.3,3)
    history = deque(maxlen=20)
    rows = []
    formula_checks = 0
    for frame in case['frames']:
        rates = dict(zip(events,frame['rates']))
        payload = dict(valid=True,full_interval=True,begin_seconds=frame['begin'],
                       end_seconds=frame['end'],observed_seconds=frame['end'],rates=rates)
        result = signals.update(payload)
        if len(history) == 20:
            means = {event:math.fsum(previous[event] for previous in history)/20 for event in set(eie+iie)}
            expected = [abs((rates[event]-means[event])/means[event]) for event in iie if means[event]>0]
            value = math.fsum(expected)/len(expected) if expected else None
            assert value is not None and math.isclose(value,result['iie'],rel_tol=1e-12,abs_tol=1e-12)
            assert all(math.isclose(means[p],result['reference'][p],rel_tol=1e-12) for p in means)
            assert result['reference_admitted']
            formula_checks += 1
        else:
            assert result['iie'] is None
        history.append(rates)
        rows.append(dict(begin=frame['begin'],end=frame['end'],**result))
    return dict(name=case['name'],seed=case['seed'],qps=case['qps'],
                load_qualified=case['load_qualified'],compliant_fraction=case['compliant_fraction'],
                roi_frames=len(rows),IIE_samples=formula_checks,rows=rows)


def main():
    OUT.mkdir(exist_ok=False)
    frozen = read(SELECTION/'frozen_features.json')
    eie = read(BASE/'detector_adaptation_20261206/training_feature_audit.json')['EIE']['provisional_features']
    iie = frozen['features']
    train_events,train = load_seed(6481)
    test_events,test = load_seed(6482)
    assert train_events == test_events
    replayed = [replay(case,train_events,eie,iie) for case in train+test]
    levels = sorted({case['qps'] for case in replayed})
    qualified = [qps for qps in levels if all(case['load_qualified'] and case['IIE_samples']>=20
                                            for case in replayed if case['qps']==qps)]
    assert qualified, 'No two-repeat level with enough valid IIE samples'
    selected_qps = max(qualified)
    selected = [case for case in replayed if case['qps']==selected_qps]
    assert len(selected)==2 and {case['seed'] for case in selected}=={6481,6482}
    values = [row['iie'] for case in selected for row in case['rows'] if row['iie'] is not None]
    tau = float(np.quantile(values,.95,method='linear'))
    write('replayed_signals.json',replayed)
    result = dict(qualified=True,application='xapian',platform='AMD EPYC7K62',
                  cores=2,ways=8,qos_ms=10,selected_qps=selected_qps,
                  qualified_levels=qualified,tau=tau,valid_IIE_samples=len(values),
                  repeats=[{k:case[k] for k in ('name','seed','qps','IIE_samples','compliant_fraction')} for case in selected],
                  quantile='P95 numpy linear',
                  rule='Both repeats>=95% full periodic P99<=10ms and>=20 valid IIE samples; highest measured qualified level; pool both repeats',
                  reference='Previous20 complete valid ROI PC intervals; evaluate before admission, abs per-term direct/mu; skip zero means; no latency/QoS filter',
                  ROI_boundary='Conservative first observed ROI report time; only full PC intervals beginning at/after this boundary; no latency-dependent admission',
                  calibration_uses_selection_seed=True,
                  independence='Calibration-development repeats6481/6482; not independent of PC-selection development. Neither formal6501-6503 nor pressure-RF holdout6472 used.',
                  frozen_IIE_features_sha256=sha(SELECTION/'frozen_features.json'),
                  evidence=dict(replay_sha256=sha(OUT/'replayed_signals.json'),
                                source_batch_sha256=sha(DATA/'batch_qualification.json'),
                                data_loader_sha256=sha(BASE/'amd_detector_data.py'),
                                calibration_script_sha256=sha(Path(__file__)),
                                runtime={p.name:sha(p) for p in (RUNTIME/'signals_live.py',RUNTIME/'moving_signals.py')}),
                  independent_formula_checks=sum(case['IIE_samples'] for case in replayed),
                  online_deployed=False,dynamic_tau_learning_qualified=False,formal_evaluation_started=False)
    write('initial_tau.json',result)
    summary = []
    for case in replayed:
        samples = [r['iie'] for r in case['rows'] if r['iie'] is not None]
        summary.append(dict(name=case['name'],qps=case['qps'],seed=case['seed'],samples=len(samples),
                            median=float(np.median(samples)),p95=float(np.quantile(samples,.95)),
                            above_tau_samples=sum(v>tau for v in samples)))
    write('steady_level_signal_summaries.json',dict(cases=summary,
          interpretation='Within fixed-load independent runs, not load-step alarm detection; above_tau is a sample count, not QoS/alarm accuracy'))
    # Freeze an adapter candidate for the subsequent online integration short test.
    rf_dir = BASE/'collector_v2_20261206/offline_rf_20261206_v2'
    bundle = dict(status='OFFLINE_ADAPTER_CANDIDATE_NOT_ONLINE_QUALIFIED',eie_features=eie,iie_features=iie,
                  A_features=['de_dis_dispatch_token_stalls1.load_queue_token_stall','de_dis_dispatch_token_stalls1.store_queue_token_stall'],
                  initial_tau=tau,calibration_qps=selected_qps,
                  reference=dict(window=20,admission='counter-only complete ROI',relative='abs((x-mu)/mu), skip zero mu'),
                  EIE=dict(alpha=.3,UCL_window=20,UCL_source='smoothed',ddof=1,L=3,epsilon=0,confirmation=3),
                  IIE=dict(confirmation=3,action_learning_interval_seconds=.5,valid_learning_samples=10,tau_quantile=.95,beta=.5),
                  A=dict(role='Native load/store queue dispatch backpressure; no exact Intel event equivalence',
                         computation='Retain separate per-instruction scaled first20 fixed-reference A; raw20 UCL ddof0 epsilon1e-6 k3'),
                  RF_model_identity_sha256=sha(rf_dir/'model_identity.json'),RF_model_unchanged=True,
                  IIE_features_identity_sha256=sha(SELECTION/'frozen_features.json'),
                  calibration_identity_sha256=sha(OUT/'initial_tau.json'),
                  EIE_selection='6462 training-only correlation/stability candidate; online detector qualification pending',
                  next_gate='Native live counter routing, fresh on-demand RF, action and .5s10sample learning/restoration short checks')
    write('sensor_adapter_candidate.json',bundle)
    print(json.dumps({key:value for key,value in result.items() if key not in ('evidence','repeats')},indent=2))


if __name__ == '__main__':
    main()
