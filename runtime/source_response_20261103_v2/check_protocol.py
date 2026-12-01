"""Negative checks of train/test separation, fixed design and safe-tau refusal."""
import copy
import json
import tempfile
from pathlib import Path
from run_response import identities, save, sha, cases_for
from freeze_threshold import freeze


def check():
    p=json.loads(Path(__file__).with_name('protocol.json').read_text())
    cases=cases_for(p,'evaluation')
    assert len(cases)==24 and len({c['id'] for c in cases})==24
    assert not set(p['calibration_seeds']) & set(p['evaluation_seeds'])
    assert {c['external_offset_seconds'] for c in cases}=={-10,0,10}
    for s in p['evaluation_seeds']:
        assert len([c for c in cases if c['seed']==s])==8
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); cal=root/'calibration';cal.mkdir()
        q=copy.deepcopy(p);q.update({'phase':'calibration','cases':cases_for(p,'calibration')})
        save(cal/'protocol.json',q);save(cal/'manifest.json',{'source_identities':identities()})
        for c in q['cases']:
            folder=cal/c['id'];folder.mkdir()
            save(folder/'summary.json',{'status':'passed','high_violation_ratio_10ms':0. if c['high_qps']==600 else .5,
                                        'high_iie_values':[.1,.2,.3]})
        freeze(cal,root/'tau.json');assert json.loads((root/'tau.json').read_text())['highest_profiled_safe_qps']==600
        for c in q['cases']:
            save(cal/c['id']/'summary.json',{'status':'passed','high_violation_ratio_10ms':1.,'high_iie_values':[1.]})
        try: freeze(cal,root/'none.json')
        except RuntimeError: pass
        else: raise AssertionError('No safe level must stop')
        assert (root/'none.failed.json').exists()
        save(cal/'manifest.json',{'source_identities':{}})
        try: freeze(cal,root/'changed.json')
        except ValueError: pass
        else: raise AssertionError('Changed source must stop')
    print('Protocol checks passed:24unique8-per-seed cells,disjoint seeds,3onset offsets,highest-safe-only,no-safe-stop,identity-stop.')


if __name__=='__main__': check()
