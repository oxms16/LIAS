"""Technical/official-model readiness and one-shot tmux attempt guard."""
import argparse
from datetime import datetime,timezone
from pathlib import Path
from design import HERE,read,save,sha


def check():
    from support import identities,state,require_idle,asset_check
    from verify_ready import verify
    verify('smoke');require_idle(state());asset_check();identity=identities()
    official=read(HERE/'local_smoke_verified.json');stamp=read(HERE/'smoke_readiness.json')
    assert official['passed'] and official['official_model_verified'] and official['phase']=='smoke'
    assert official['source_identities']==identity and official['audit_sha256']==stamp['audit_sha256']
    assert official['acquisition_root']==stamp['root'] and official['model_sha256']==read(HERE/'model_identity.json')['model_sha256']
    return identity


def main():
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--check',action='store_true');g.add_argument('--start',action='store_true');g.add_argument('--finish',type=int);a=p.parse_args()
    if a.finish is not None:
        complete=(HERE/'completion.json').exists()
        if complete:
            root=Path((HERE/'latest_run.txt').read_text().strip())/'data'
            assert read(HERE/'completion.json')['root']==str(root) and read(root/'batch_summary.json')['all_passed']
        record=dict(exit_code=a.finish,acquisition_complete=complete,official_model_verification_pending=True,
                    finished_UTC=datetime.now(timezone.utc).isoformat())
        save(HERE/'experiment_exit.json',record)
        if a.finish==0:
            from support import identities
            assert complete and identities()==read(HERE/'experiment_started.json')['source_identities']
        print(__import__('json').dumps(record));return
    identity=check()
    if a.start:
        assert not (HERE/'completion.json').exists()
        with (HERE/'experiment_started.json').open('x',encoding='utf-8') as f:
            __import__('json').dump(dict(started_UTC=datetime.now(timezone.utc).isoformat(),source_identities=identity),f,indent=2);f.write('\n')
    print(__import__('json').dumps(dict(passed=True,started=a.start,model_sha256=read(HERE/'model_identity.json')['model_sha256'])))


if __name__=='__main__':main()
