"""Read-only diagnosis of the retained independent audit failure."""
import inspect
import json
from pathlib import Path

import audit
from design import parameters, read


source=inspect.getsource(audit.formula_and_sampling)
old="assert eligible == signal.get('stable_admitted',eligible)"
new="""if signal.get('stable_admitted',False) and not eligible:
            print(json.dumps(dict(case=current_case,frame_id=f['stream_frame_id'],begin=combined['begin_seconds'],end=combined['end_seconds'],
                  observed=f['observed_seconds'],eligible=eligible,recorded=signal.get('stable_admitted'),
                  report=report,last_action=last_action,reference_count=len(reference)),ensure_ascii=False))
            raise AssertionError('unqualified stable admission')
        if signal['state'] == 'observed' and eligible and not signal.get('stable_admitted',False):
            print(json.dumps(dict(case=current_case,frame_id=f['stream_frame_id'],begin=combined['begin_seconds'],end=combined['end_seconds'],
                  observed=f['observed_seconds'],eligible=eligible,recorded=signal.get('stable_admitted'),
                  report=report,last_action=last_action,reference_count=len(reference)),ensure_ascii=False))
        eligible = signal.get('stable_admitted',eligible)"""
assert old in source
exec(source.replace(old,new),audit.__dict__)

root=Path(__import__('sys').argv[1])
for case in read(root/'protocol.json')['cases']:
    current_case=case['id']
    audit.current_case=current_case
    folder=root/current_case
    frames=[json.loads(line) for line in (folder/'frames.jsonl').read_text().splitlines()]
    try:
        audit.formula_and_sampling(frames,read(folder/'reports.json'),read(folder/'actions.json'),parameters(case))
    except AssertionError:
        print('FAIL',current_case)
        raise
    print('PASS',current_case,flush=True)
