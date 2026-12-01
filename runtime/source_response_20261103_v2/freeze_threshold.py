"""Freeze IIE tau from calibration only; fail rather than tune on evaluation."""
import argparse
import json
from pathlib import Path
import numpy as np
from run_response import identities, save, sha


def freeze(root, output):
    if output.exists(): raise FileExistsError('Refuse to overwrite frozen threshold')
    p=json.loads((root/'protocol.json').read_text())
    manifest=json.loads((root/'manifest.json').read_text())
    if p['phase']!='calibration' or manifest['source_identities']!=identities():
        raise ValueError('Calibration source identity mismatch')
    groups=[]
    for q in p['calibration_qps']:
        runs=[]
        for c in p['cases']:
            if c['high_qps']!=q: continue
            path=root/c['id']/'summary.json'; r=json.loads(path.read_text())
            runs.append({'case':c['id'],'summary_sha256':sha(path),'status':r['status'],
                         'violation10':r['high_violation_ratio_10ms'],'samples':r['high_iie_values'],
                         'safe':r['status']=='passed' and r['high_violation_ratio_10ms'] is not None and
                         r['high_violation_ratio_10ms']<=1-p['safe_report_fraction']+1e-12})
        groups.append({'qps':q,'runs':runs,'safe':len(runs)==len(p['calibration_seeds']) and all(r['safe'] and r['samples'] for r in runs)})
    safe=[g for g in groups if g['safe']]
    if not safe:
        save(output.with_suffix('.failed.json'),{'reason':'No safe calibration level; evaluation not started','groups':groups})
        raise RuntimeError('No safe calibration level; keep all data and ask for analysis, do not retune automatically')
    chosen=max(safe,key=lambda g:g['qps']); samples=[v for r in chosen['runs'] for v in r['samples']]
    result={'tau':float(np.quantile(samples,p['tau_quantile'])),'highest_profiled_safe_qps':chosen['qps'],
            'sample_count':len(samples),'source_identities':manifest['source_identities'],'groups':groups,
            'scope':'Independent new-union-counter development threshold; no evaluation data used'}
    save(output,result); print(json.dumps({'tau':result['tau'],'highest_safe_qps':chosen['qps'],'samples':len(samples)}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('calibration',type=Path); parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args(); freeze(args.calibration,args.out)
