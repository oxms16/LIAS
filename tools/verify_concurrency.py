"""Verify published concurrency hashes and reproduce every recorded observer stream."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
FAMILIES=('concurrent_detection_20261207','three_lc_detection_20261207')


def worker(family):
    sys.path.insert(0,str(ROOT/'runtime'/family))
    from audit import audit
    from independent_formula_audit import check
    data=ROOT/'data/concurrency_20261207'/family
    runs=sorted(p.parent for p in (data/'runs').rglob('frames.jsonl'))
    frames=0
    for folder in runs:
        recorded=json.loads((folder/'audit.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)
            for name in ('plan.json','effective_configs.json','status.json','restoration.json','frames.jsonl','signals.jsonl'):
                shutil.copyfile(folder/name,target/name)
            for app in json.loads((folder/'effective_configs.json').read_text()):
                (target/app).mkdir();shutil.copyfile(folder/app/'perf.txt',target/app/'perf.txt')
            assert audit(target)==recorded,folder
            independent=check(target);frames+=independent['frames']
        if family.startswith('three') and folder.name.startswith('profile_'):
            from calibration import profile_observations
            observed=profile_observations(folder)
            registry=json.loads((data/'calibration/registry.json').read_text())
            original=next(r for r in registry['evidence'] if Path(r['folder']).name==folder.name)
            for key in ('application','qps','seed','values','periods','compliant_fraction','safe'):
                assert observed[key]==original[key],(folder,key)
    if family.startswith('three'):
        from calibration import quantile
        registry=json.loads((data/'calibration/registry.json').read_text())
        for app,r in registry['applications'].items():
            values=[v for e in registry['evidence'] if e['application']==app and e['qps']==r['selected_qps'] for v in e['values']]
            assert quantile(values)==r['tau']
    print(f'{family}: {len(runs)} runs, {frames} frames; raw counts, formula replay and restoration records PASS')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--family',choices=FAMILIES);args=parser.parse_args()
    if args.family:worker(args.family)
    else:
        manifest=json.loads((ROOT/'provenance/concurrency_20261207_sources.json').read_text())
        for name,record in manifest['files'].items():
            assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==record['exported_sha256'],name
        for family in FAMILIES:subprocess.run([sys.executable,__file__,'--family',family],check=True)
        print('Published concurrency file hashes PASS; evidence is not modified by verification.')
