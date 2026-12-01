"""Meaningful mode-isolation, freshness, pause and ticket-integrity checks."""
import json
from pathlib import Path
from controller import Controller


def check():
    p=json.loads((Path(__file__).parent/'protocol.json').read_text())
    def trigger(mode,eie=.5,ucl=.4,iie=2.,cores=3,ways=8):
        c=Controller(mode,1.,p)
        obs={'state':'observed','eie':eie,'ucl':ucl,'ucl_ready':True,'iie':iie}
        for _ in range(2):
            t=c.observe(obs,cores,ways); assert not t['eie_branch'] and not t['iie_branch']
        return c,c.observe(obs,cores,ways)
    c,t=trigger('A',eie=.3,ucl=.4,iie=0); assert t['needs_rf']
    try: c.resolve(t)
    except RuntimeError: pass
    else: raise AssertionError('Allowed stale/missing RF')
    out=c.resolve(t,1); assert out['to_cores']==4
    try: c.resolve(t,1)
    except RuntimeError: pass
    else: raise AssertionError('Duplicate action ticket accepted')
    c,t=trigger('B',eie=.3,ucl=.4,iie=0); assert not t['needs_rf'] and not c.resolve(t)['changes_resources']
    for mode in ['C','I']:
        c,t=trigger(mode,eie=.1,ucl=.4); out=c.resolve(t)
        assert out['to_cores']==5 and out['to_ways']==8 and not t['needs_rf']
    c,t=trigger('I',iie=0); assert not t['needs_rf'] and not c.resolve(t)['changes_resources']
    c,t=trigger('C'); c.gap(); out=c.resolve(t,2)
    assert out['to_cores']==5 and out['to_ways']==10  # gap retains already-confirmed decision, no doubleCPU
    c,t=trigger('C',cores=5,ways=12); assert not t['needs_rf'] and not c.resolve(t)['changes_resources']
    c=Controller('C',1.,p); obs={'state':'observed','eie':.5,'ucl':.4,'ucl_ready':True,'iie':2.}
    c.observe(obs,3,8); c.observe(obs,3,8); c.gap()
    assert not c.observe(obs,3,8)['eie_branch']
    c,t=trigger('B'); c.observe(obs,3,8)
    try: c.resolve(t,1)
    except RuntimeError: pass
    else: raise AssertionError('Stale ticket accepted')
    print(json.dumps({'passed':True,'checks':['A/B threshold isolation','B/C IIE switch','I no RF',
       'fresh RF required','single-use ticket','gap resets streak not confirmed ticket','combined max CPU',
       'resource caps skip RF','stale ticket rejected']}))


if __name__=='__main__':check()
