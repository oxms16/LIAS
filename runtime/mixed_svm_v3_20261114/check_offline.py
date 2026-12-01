"""Matrix, causal routing, qualified formulas and original-model parity checks; no workloads."""
import ast
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
from design import HERE,SOURCES,FEATURES,read,save,sha,spec,parameters,cases,main_features,joint_features,label_frame
from signals import Signals,Bank
from shadow import observe
from reference import formula_audit,replay,equal
from svm_inference import FrozenSVM


def main():
    rows=cases('evaluation');smoke=cases('smoke');p=parameters();s=spec()
    assert len(rows)==24 and len(smoke)==4 and sum(c['expected_requests'] for c in rows)==5184000
    assert sum(c['warmup_requests'] for c in rows)==216000
    assert sum(c['expected_requests'] for c in smoke)==594000 and sum(c['warmup_requests'] for c in smoke)==36000
    assert len(main_features())==22 and len(joint_features())==30 and len(FEATURES)==10
    assert s['pmu_mux_interval_ms']==1 and p['minimum_runtime_percent']==10
    import pmu
    with TemporaryDirectory() as folder:
        target=Path(folder)/'mux';target.write_text('4\n');old_path=pmu.PATH;pmu.PATH=target
        def fake_sudo(argv,check):
            ast.parse(argv[4])
            Path(argv[-2]).write_text(argv[-1]+'\n')
        try:
            with patch.object(pmu.subprocess,'run',side_effect=fake_sudo):
                scope=pmu.PMUScope(Path(folder),1)
                try:
                    scope.enter();assert target.read_text().strip()=='1'
                    raise RuntimeError('deliberate qualification exception')
                except RuntimeError:pass
                finally:scope.restore()
                assert target.read_text().strip()=='4' and read(Path(folder)/'pmu_restoration.json')['restored']
        finally:pmu.PATH=old_path
    assert {c['seed'] for c in rows}=={2801,2802,2803} and {c['seed'] for c in smoke}=={2851}
    for seed in [2801,2802,2803]:
        assert {(c['traffic'],c['external']) for c in rows if c['seed']==seed}=={(a,b) for a in [False,True] for b in ['none','cpu','cache','memory']}
    m=read(HERE/'model_identity.json')
    assert sha(HERE/'SVM_candidate.joblib')==m['model_sha256']=='d4d115b005e524340180f3ceaae7196ced828c8c87315d0a8199455e0d45d298'
    assert sha(HERE/'svm_arrays.npz')==m['array_sha256'] and sha(HERE/'portable_parity_fixture.npz')==m['fixture_sha256']
    assert m['feature_order']==FEATURES and m['training_seeds']==[2501,2502,2503]
    with np.load(HERE/'portable_parity_fixture.npz',allow_pickle=False) as z:
        pred,decision,_=FrozenSVM().infer(z['x'])
        assert np.array_equal(pred,z['prediction']) and np.allclose(decision,z['decision'],rtol=1e-10,atol=1e-10)
        parity_rows=len(pred)
    # Smooth changes, an invalid interval and a real gap exercise both independent formula replays.
    signal=Signals(p['eie_features'],p['iie_features'],20,20,.3,3.,1.);bank=Bank(p,s['tau']);frames=[]
    for i in range(180):
        rates={n:float(1000+(i%7)*3+j+(i>=60)*(j+1)*40) for j,n in enumerate(main_features())}
        valid=i!=75;begin=float(i+(i>=110));end=begin+1
        f=dict(kind='main',stream_frame_id=i,eligible_roi=True,suppress_detector=False,valid=valid,rates=rates,
               begin_seconds=begin,end_seconds=end,observed_seconds=end+.02,interval_seconds=1.)
        common=signal.update(rates if valid else None);channels,iie=bank.observe(f,common)
        f.update(signals=common,source_detectors=channels,iie_observer=iie);frames.append(f)
    baseline,_=formula_audit(frames,p);snap,_=replay(frames,p,s['tau'])
    assert equal(baseline,signal.baseline) and equal(snap,bank.snapshot())
    for e in [False,True]:
        for a in [False,True]:
            for state in [None,False,True]:
                iie=dict(alarm=state is True,ready=state is not None,above=state is True)
                c={'original10':dict(alarm=e,ready=True),'stall2_per_instruction':dict(alarm=a,ready=True)}
                r=observe(c,iie)
                assert r['would_request_classifier']==(a or (e and state is False))
                assert r['would_request_iie_cpu']==(state is True)
                assert r['actual_alarm_classifier_call'] is r['actual_resource_action'] is None
    c=next(c for c in rows if c['traffic'] and c['external']=='cache')
    driver=[dict(kind='qps',observed_seconds=60.,requested_qps=1800),dict(kind='qps',observed_seconds=180.,requested_qps=600)]
    for t,expected in [(50,(0,0)),(75,(1,0)),(110,(1,2)),(160,(1,0)),(210,(0,0))]:
        truth=label_frame(dict(begin_seconds=t,end_seconds=t+1),c,0.,90.,150.,driver)
        assert truth['scored'] and (truth['traffic_label'],truth['external_label'])==expected
    assert not label_frame(dict(begin_seconds=59.5,end_seconds=60.5),c,0.,90.,150.,driver)['scored']
    for name in SOURCES:
        q=HERE/name;assert q.exists(),name
        if q.suffix=='.py':ast.parse(q.read_text(encoding='utf-8'),filename=name)
        if q.suffix=='.sh':assert b'\r' not in q.read_bytes()
    engine=ast.parse((HERE/'engine.py').read_text(encoding='utf-8'))
    assert sum(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='apply' for n in ast.walk(engine))==1
    for name in ['engine.py','signals.py','shadow.py','svm_inference.py','local_verify.py']:
        tree=ast.parse((HERE/name).read_text(encoding='utf-8'))
        assert not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr in ['fit','partial_fit','fit_transform'] for n in ast.walk(tree))
    parent=HERE.parent/'classifier_unseen_20261113'
    assert all(sha(HERE/n)==sha(parent/n) for n in ['actor.py','pressure.py','monitoring.py'])
    result=dict(passed=True,formal_runs=24,formal_requests=5184000,warmup_requests=216000,technical_runs=4,
        technical_requests=594000,parity_rows=parity_rows,qualified_formulas_independently_replayed=True,unknown_routing_checked=True,
        raw_joint_events=30,main_events=22,svm_events=10,models_changed=False,actions_enabled=False,
        scope='Technical validity only; predictive correctness/latency never a readiness or retry gate.')
    save(HERE/'offline_checks.json',result);print(json.dumps(result))


if __name__=='__main__':main()
