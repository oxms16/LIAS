"""Audited technical readiness/completion; no favorable classification gate."""
import argparse
from pathlib import Path
from design import HERE,read,save,sha
def verify(phase='smoke'):
    from support import identities,state,require_idle
    target=HERE/('smoke_readiness.json' if phase=='smoke' else 'completion.json');stamp=read(target)
    assert stamp['source_identities']==identities()
    root=Path(stamp['root']);assert sha(root/'read_only_audit.json')==stamp['audit_sha256'] and read(root/'read_only_audit.json')['passed']
    for name,h in stamp['summaries'].items():assert sha(root/name)==h
    require_idle(state());return dict(stamp=target.name,sha256=sha(target))
def stamp(root,phase):
    from support import identities,state,require_idle
    from audit import audit
    result=audit(root,live=True);assert result==read(root/'read_only_audit.json') and result['phase']==phase
    if phase=='evaluation':verify('smoke')
    require_idle(state());target=HERE/('smoke_readiness.json' if phase=='smoke' else 'completion.json');assert not target.exists()
    save(target,dict(root=str(root),source_identities=identities(),audit_sha256=sha(root/'read_only_audit.json'),totals=result['totals'],
                     summaries={r['case']+'/summary.json':sha(root/r['case']/'summary.json') for r in result['runs']},
                     scope='Joint raw data and portable frozen SVM replay complete; original sklearn1.8 verification follows locally, no fitting. Poor signals/accuracy/latency retained.',official_model_verification_pending=True))
if __name__=='__main__':
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--smoke',type=Path);g.add_argument('--evaluation',type=Path);g.add_argument('--require-smoke',action='store_true');a=p.parse_args()
    phase='evaluation' if a.evaluation else 'smoke'
    if a.smoke or a.evaluation:stamp((a.smoke or a.evaluation).resolve(),phase)
    print(__import__('json').dumps(dict(passed=True,**verify(phase))))
