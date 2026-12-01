"""Generate manifests and isolated runtime only; never run hardware."""
import argparse
from pathlib import Path
from protocol import plan, write, sha, SOURCE
from materialize import build

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True)
    p.add_argument('--runtime',type=Path,required=True);p.add_argument('--ranking',type=Path)
    a=p.parse_args();before={p.name:sha(p) for p in SOURCE.glob('*.py')}
    a.out.mkdir(parents=True,exist_ok=False)
    for family in ['replay','sampling','pc','learning','threshold']:
        write(a.out/(family+'.json'),plan(family,a.ranking))
    build(a.runtime)
    after={p.name:sha(p) for p in SOURCE.glob('*.py')}
    if before!=after:raise RuntimeError('Frozen source changed')
    write(a.out/'preparation_audit.json',dict(original_source_unchanged=True,original_sha256=before,
          hardware_started=False,plans=['replay','sampling','pc','learning','threshold']))
    print(f'Prepared {a.out}; runtime {a.runtime}; no hardware execution')
