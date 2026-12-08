"""Reconstruct all logged fixed-resource detector outputs from raw perf intervals."""
import argparse
import json
from pathlib import Path
from detection import Observers
from perf_frames import PerfFrames


def rows(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def audit(root):
    p=json.loads((root/'plan.json').read_text())
    configs=json.loads((root/'effective_configs.json').read_text())
    status=json.loads((root/'status.json').read_text())
    recovery=json.loads((root/'restoration.json').read_text())
    frames,signals=rows(root/'frames.jsonl'),rows(root/'signals.jsonl')
    if not status['ok'] or not recovery['ok']:raise ValueError('Run/restoration failed')
    if len(frames)!=len(signals):raise ValueError('Frame/signal count mismatch')
    observers=Observers(configs)
    for frame,expected in zip(frames,signals):
        actual=observers.observe(frame['application'],frame)
        if actual!=expected:raise ValueError('Detector replay mismatch')
    per_app={}
    for app,engine in observers.engines.items():
        stored=[f for f in frames if f['application']==app]
        raw=PerfFrames(root/app/'perf.txt',engine.config.detection_features,p['minimum_runtime_percent']).poll()
        if len(raw)<len(stored):raise ValueError('Missing raw frames')
        for r,f in zip(raw,stored):
            for key in ('perf_seconds','interval_seconds','valid','rates','events'):
                if r[key]!=f[key]:raise ValueError('Raw PC mismatch: '+key)
        good=sum(f['valid'] and f['full_interval'] for f in stored)
        coverage=good/len(stored) if stored else 0
        ready=next((s['end_seconds'] for s in signals if s['application']==app and s['signals']['ucl_ready']),None)
        if coverage<.9 or ready is None:raise ValueError('Acquisition coverage/readiness insufficient: '+app)
        if engine.learning or engine.controller.s3.tau!=configs[app]['learning']['initial_tau']:
            raise ValueError('Unexpected post-action learning')
        per_app[app]=dict(frames=len(stored),valid=good,coverage=coverage,first_ready_seconds=ready,
                         raw_frames=len(raw),tau_unchanged=True)
    result=dict(passed=True,applications=per_app,raw_count_and_signal_replay=True,restoration_ok=True)
    (root/'audit.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('run',type=Path);args=parser.parse_args()
    print(json.dumps(audit(args.run),indent=2))
