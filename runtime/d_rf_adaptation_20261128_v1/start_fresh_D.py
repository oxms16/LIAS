"""Explicit entry point for a separately reviewed fresh D experiment version."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'candidate_source'
sys.path.insert(0,str(SOURCE))
from common import read,save,sha
from supervise import wait_for_runner


def run(out):
    out.mkdir(parents=True,exist_ok=False)
    manifest=read(HERE/'fresh_execution_identity.json')
    def verify():assert all(sha(HERE/n)==digest for n,digest in manifest['files'].items())
    def command(phase,args):
        verify()
        with (out/(phase+'.log')).open('w') as log:
            p=subprocess.Popen([sys.executable,str(HERE/'d_recognition_retest.py'),*map(str,args)],stdout=log,stderr=subprocess.STDOUT)
            try:
                def inspect():save(out/'status.json',{'state':'running','phase':phase,'pid':p.pid,'inspection_seconds':3600})
                code=wait_for_runner(p,inspect,3600)
            except BaseException:
                if p.poll() is None:
                    import signal
                    p.send_signal(signal.SIGINT);p.wait()
                raise
        if code:raise RuntimeError(phase+' failed; preserve evidence, never retry because accuracy is low')
    try:
        verify()
        args=['--source',SOURCE,'--input',HERE/'fresh_D36_input.json']
        command('technical12',args+['--phase','technical','--out',out/'technical'])
        q=out/'technical/technical_qualification.json';assert read(q)['passed']
        command('formal36',args+['--phase','evaluation','--qualification',q,'--out',out/'formal'])
        import joblib
        import numpy as np
        from rf_inference import FrozenRF
        from d_recognition_retest import metrics
        mapping=read(out/'formal/completed_cases.json');compared={}
        for app in ['masstree','specjbb','login']:
            roots=[out/'formal'/v for v in mapping.values() if read(out/'formal'/v/'case.json')['application']==app]
            results=[read(p/'D_result.json') for p in roots]
            inputs=[s['input'] for r in results for s in r['samples']]
            truth=[r['ground_truth'] for r in results for s in r['samples']]
            candidate=[s['prediction'] for r in results for s in r['samples']]
            historical=HERE/'historical_models'/app
            model=joblib.load(historical/'RF_candidate.joblib')
            old,prob,_=FrozenRF(historical/'rf_arrays.npz').infer(inputs)
            assert np.array_equal(old,model.predict(inputs)) and np.allclose(prob,model.predict_proba(inputs),atol=1e-12,rtol=1e-12)
            assert len(truth)==360
            compared[app]={'historical':metrics(truth,old.astype(int).tolist()),'adapted':metrics(truth,candidate),
                'comparison_scope':'Exactly the same fresh physical inputs, GT and fixed windows',
                'per_run':[{'case':r['case'],'historical':metrics([r['ground_truth']]*30,
                    model.predict([s['input'] for s in r['samples']]).astype(int).tolist()),'adapted':r['metrics']} for r in results]}
        verify();save(out/'fresh_paired_RF_results.json',{'applications':compared,'fresh_formal_runs':36,
            'technical_runs_separate':12,'wrong_predictions_preserved':True})
        save(out/'status.json',{'state':'complete','phase':'fresh_D36_complete','formal_runs':36})
    except BaseException as exc:
        save(out/'status.json',{'state':'needs_attention','error':repr(exc)});raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.out.resolve())
