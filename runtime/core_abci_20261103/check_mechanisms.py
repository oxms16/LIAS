"""Check isolation of mode switches, invalid intervals and resource budgets."""
import json
import math
from mechanisms import Signals, Decisions, partition, cpu_set


def branch_checks():
    def decision(mode, eie, ucl, iie, rf):
        d = Decisions(mode, tau=1., k=3)
        obs = {'state': 'observed', 'eie': eie, 'ucl': ucl, 'ucl_ready': True, 'iie': iie}
        rows = [d.update(obs, rf, 3, 8) for _ in range(3)]
        assert rows[0]['proposed'] is None and rows[1]['proposed'] is None
        return rows[2]
    # Same input/IIE; only A crosses its threshold.
    assert decision('A', .3, .4, 0., 1)['proposed']['cores'] == 4
    assert decision('B', .3, .4, 0., 1)['proposed'] is None
    # Same EIE threshold; only C/I may act on IIE.
    assert decision('B', .1, .4, 2., 1)['proposed'] is None
    assert decision('C', .1, .4, 2., 1)['proposed']['cores'] == 5
    assert decision('I', .1, .4, 2., 1)['proposed']['cores'] == 5
    assert decision('I', .5, .4, 0., 2)['proposed'] is None
    both = decision('C', .5, .4, 2., 2)
    assert both['proposed']['cores'] == 5 and both['proposed']['ways'] == 10
    assert decision('B', .5, .4, 0., 0)['rf0_seeded_fallback'] in [1, 2]
    d = Decisions('C', tau=1.)
    obs = {'state': 'observed', 'eie': .5, 'ucl': .4, 'ucl_ready': True, 'iie': 2.}
    for _ in range(2): d.update(obs, 1, 3, 8)
    d.update({'state': 'invalid'}, 0, 3, 8)
    assert d.update(obs, 1, 3, 8)['proposed'] is None
    assert Decisions('C', tau=1., k=1).update(obs, 2, 5, 12)['proposed'] is None
    assert cpu_set('0-2') == cpu_set('0,1,2')
    assert cpu_set('3-9') == cpu_set('3,4,5,6,7,8,9')
    for c in range(3, 6):
        for w in range(8, 13):
            p = partition(c, w)
            lc, be = int(p['lc_mask'], 16), int(p['be_mask'], 16)
            assert not lc & be and lc | be == (1 << 20)-1
            assert lc.bit_count() == w and be.bit_count() == 20-w
            assert set(p['lc_cpus'].split(',')).isdisjoint(p['be_cpus'].split(','))
    s = Signals(['e'], ['i'], baseline_frames=2, window=3)
    s.update({'e': 100., 'i': 100.}); s.update({'e': 100., 'i': 100.})
    a = s.update({'e': 50., 'i': 200.})
    assert a['raw_eie'] == .5 and a['eie'] == .5 and a['iie'] == 1.
    assert s.update(None)['state'] == 'invalid'
    s.update({'e': 100., 'i': 100.}); a = s.update({'e': 100., 'i': 100.})
    assert a['ucl_ready'] and math.isfinite(a['ucl'])
    # Raw sequence(.5,0,0): mean1/6 and population variance1/18.
    # This fails if the code accidentally uses the smoothed window instead.
    expected_ucl = 1/6+3*(math.sqrt(1/18)+1e-6)*math.sqrt(.3/1.7)
    assert math.isclose(a['ucl'], expected_ucl, abs_tol=1e-12)
    assert math.isclose(a['eie'], .245, abs_tol=1e-12)
    return {'passed': True, 'checks': ['A/B threshold isolation', 'B/C IIE isolation', 'I ignores EIE actions',
            'k3 persistence/invalid reset', 'combined CPU max merge', 'CPU/cache budgets and complements',
            'historical RF0 fallback recorded/seeded', 'abs EIE/signed IIE/first-EWMA/raw-window warmup']}


if __name__ == '__main__':
    print(json.dumps(branch_checks()))
