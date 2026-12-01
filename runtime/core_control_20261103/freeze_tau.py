"""Independent noBE observer calibration; no evaluation-derived thresholds."""
import argparse
import json
from pathlib import Path
import numpy as np
from common import identities,save,sha


def freeze(root,out):
    if out.exists():raise FileExistsError('Refuse to overwrite frozen tau')
    p=json.loads((root/'protocol.json').read_text());manifest=json.loads((root/'manifest.json').read_text())
    if p['phase']!='calibration' or identities()!=manifest['source_identities']:raise RuntimeError('Wrong phase/source identities')
    batch=json.loads((root/'batch_summary.json').read_text())
    if not batch['all_passed'] or batch['completed']!=6:raise RuntimeError('Calibration incomplete; evaluation not started')
    groups=[];records=[]
    for q in p['calibration_qps']:
        runs=[]
        for case in p['cases']:
            if case['high_qps']!=q:continue
            path=root/case['id']/'summary.json';r=json.loads(path.read_text())
            record={'case':case['id'],'summary_path':str(path.resolve()),'summary_sha256':sha(path),'status':r['status'],
                    'samples':r['high_iie_values'],'violation10':r['high_violation_ratio_10ms']}
            record['safe']=r['status']=='passed' and record['samples'] and record['violation10'] is not None and record['violation10']<=1-p['safe_report_fraction']+1e-12
            record['safe']=bool(record['safe']);runs.append(record);records.append(record)
        groups.append({'qps':q,'runs':runs,'safe':len(runs)==len(p['calibration_seeds']) and all(r['safe'] for r in runs)})
    safe=[g for g in groups if g['safe']]
    if not safe:
        save(out.with_suffix('.failed.json'),{'reason':'No tested safe level; retain all results and stop','groups':groups})
        raise RuntimeError('No safe independent calibration level; do not tune on evaluation')
    chosen=max(safe,key=lambda x:x['qps']);samples=[v for r in chosen['runs'] for v in r['samples']]
    result={'tau':float(np.quantile(samples,p['tau_quantile'])),'highest_profiled_safe_qps':chosen['qps'],'sample_count':len(samples),
            'source_identities':manifest['source_identities'],'groups':groups,'calibration_runs':records,
            'scope':'independent same-collector fixed-resource development calibration; not a universal or final manuscript tau'}
    save(out,result);print(json.dumps({'tau':result['tau'],'highest_safe_qps':chosen['qps'],'samples':len(samples)}),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('calibration',type=Path);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();freeze(a.calibration.resolve(),a.out.resolve())
