"""Package only new experiment code and a frozen runtime source copy."""
import argparse
from zipfile import ZipFile, ZIP_DEFLATED
from protocol import HERE, SOURCE

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args()
    with ZipFile(a.out,'x',compression=ZIP_DEFLATED) as z:
        for f in HERE.iterdir():
            if f.is_file() and (f.suffix in ['.py','.sh'] or f.name=='README.md'):
                z.write(f,'hyperparameter_20261130/'+f.name)
        for f in SOURCE.iterdir():
            if f.is_file() and f.suffix in ['.py','.json']:
                z.write(f,'hyperparameter_source_20261130/'+f.name)
        for f in (SOURCE/'models').rglob('*'):
            if f.is_file():z.write(f,'hyperparameter_source_20261130/'+f.relative_to(SOURCE).as_posix())
    print(a.out)
