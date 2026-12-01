"""Read-only package/plan check; never imports hardware collectors."""
import argparse
import ast
from pathlib import Path
from protocol import SOURCE, read, sha, write
from hardware import validate_plan

def check(plan_path,runtime):
    plan=read(plan_path);origin=read(runtime/'hyperparameter_origin.json')
    checks={
        'source_matches_plan':origin['original']==plan['source_sha256'],
        'frozen_source_unchanged':all(sha(SOURCE/name)==digest for name,digest in origin['original'].items()),
        'derived_sources_unchanged':all(sha(runtime/name)==digest for name,digest in origin['derived'].items()),
        'feature_identity_matches_plan':sha(runtime/'models/xapian/model_identity.json')==plan['model_identity_sha256'],
    }
    for p in runtime.glob('*.py'):ast.parse(p.read_text(encoding='utf-8'),filename=str(p))
    checks['python_syntax']=True
    blocked=[v['id'] for v in plan['variants'] if v['blocked']]
    if plan['family']!='replay' and not blocked:validate_plan(plan)
    return dict(checks=checks,code_checks_passed=all(checks.values()),blocked_variants=blocked,
        local_package_ready=all(checks.values()) and not blocked,
        hardware_qualified=False,hardware_started=False,
        formal_runs=plan['physical_runs'],scope='Local syntax/source/plan checks only; Linux technical qualification still required')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--runtime',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();result=check(a.plan,a.runtime)
    if a.out.exists():raise FileExistsError(a.out)
    write(a.out,result);print(result)
    raise SystemExit(0 if result['local_package_ready'] else 1)
