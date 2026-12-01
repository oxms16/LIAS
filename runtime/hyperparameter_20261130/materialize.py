"""Build an isolated, parameterized runtime; never edit the frozen source."""
import ast
import shutil
from pathlib import Path
from protocol import SOURCE, EXPERIMENTS, read, write, sha

def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f'Source drift: expected {count} occurrences of {old!r}')
    return text.replace(old, new)

def controller_source(text):
    text = replace(text, 'def q95(values):', 'def quantile(values, q=.95):')
    text = replace(text, 'at=(len(v)-1)*.95', 'at=(len(v)-1)*q')
    text = replace(text, 'def __init__(self,tau):', 'def __init__(self,tau,settings=None):\n        self.settings=settings or {};self.n=self.settings.get("learning_n",10);self.k=self.settings.get("iie_k",3);self.beta=self.settings.get("beta",.5);self.q=self.settings.get("quantile",.95)')
    text = replace(text, "len(e['fit'])<10", "len(e['fit'])<self.n")
    text = replace(text, "len(e['fit'])==10", "len(e['fit'])==self.n")
    text = replace(text, "q95([x['value'] for x in e['fit']])", "quantile([x['value'] for x in e['fit']],self.q)")
    text = replace(text, ".5*old+.5*e['candidate_tau']", "(1-self.beta)*old+self.beta*e['candidate_tau']", count=2)
    text = replace(text, 'min(3,self.count+1)', 'min(self.k,self.count+1)')
    text = replace(text, 'self.count>=3', 'self.count>=self.k')
    return replace(text, 'self.s3=S3(tau)', 'self.s3=S3(tau,p["hyperparameters"])')

def signals_source(text):
    text = replace(text, 'scale, _floor=None):', 'scale, _floor=None, confirmation=3):')
    return replace(text, 'EIE(window, alpha, scale, 3,', 'EIE(window, alpha, scale, confirmation,')

def engine_source(text):
    text = replace(text, "p['alpha'],p['ucl_L'])", "p['alpha'],p['ucl_L'],confirmation=p['hyperparameters']['eie_k'])")
    text = replace(text, 'main_interval_ms=1000;pair_first=None', "main_interval_ms=p['hyperparameters']['normal_ms'];pair_first=None", count=2)
    # Half-second learning suppresses IIE actions and aggregates full 1-second EIE frames.
    # Fixed-resource 0.5-second monitoring must instead use the normal observation branch.
    text = replace(text, 'if main_interval_ms==500:', "if main_interval_ms==500 and control.s3.epoch is not None and len(control.s3.epoch['fit'])<control.s3.n:")
    text = replace(text, 'main_interval_ms=500;pair_first=None;main=new_main()', "main_interval_ms=p['hyperparameters']['learning_ms'];pair_first=None;main=new_main()")
    return replace(text, "if main is not None and main_interval_ms==500 and control.s3.epoch is not None and len(control.s3.epoch['fit'])>=10:",
        "if main is not None and control.s3.epoch is not None and len(control.s3.epoch['fit'])>=control.s3.n and main_interval_ms!=p['hyperparameters']['normal_ms']:")

def build(destination):
    destination = Path(destination).resolve()
    if destination.parent != EXPERIMENTS.resolve() or destination.exists():
        raise ValueError('Use a new sibling directory under experiments; no overwrite')
    # Prepare all transformations before creating output, so source drift fails early.
    changes = {'controller.py': controller_source((SOURCE/'controller.py').read_text(encoding='utf-8')),
               'signals_live.py': signals_source((SOURCE/'signals_live.py').read_text(encoding='utf-8')),
               'case_engine.py': engine_source((SOURCE/'case_engine.py').read_text(encoding='utf-8'))}
    for name, content in changes.items():
        ast.parse(content, filename=name)
    destination.mkdir()
    for p in SOURCE.iterdir():
        if p.is_file() and p.suffix in ['.py', '.json']:
            shutil.copyfile(p, destination/p.name)
    shutil.copytree(SOURCE/'models', destination/'models')
    for name, content in changes.items():
        (destination/name).write_text(content, encoding='utf-8')
    files = sorted(p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file() and p.name != 'source_files.json')
    write(destination/'source_files.json', files)
    write(destination/'hyperparameter_origin.json', dict(source=str(SOURCE), original={p.name:sha(p) for p in SOURCE.glob('*.py')},
          derived={p.name:sha(p) for p in destination.glob('*.py')}, changed=list(changes)))
    return destination

if __name__ == '__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True)
    print(build(p.parse_args().out))
