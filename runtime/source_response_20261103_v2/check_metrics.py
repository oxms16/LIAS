"""Meaningful controls for signed cancellation, adaptation and causal alarms."""
import copy
import json
from pathlib import Path
from metrics import SourceSignals


def check():
    p = json.loads(Path(__file__).with_name('protocol.json').read_text())
    p.update({'eie_features': ['a','b'], 'iie_features': ['c'], 'baseline_frames': 2, 'ucl_window': 3,
              'alpha': .3, 'consecutive': 3})
    s = SourceSignals(p, tau=1.)
    baseline = {'a': 10., 'b': 10., 'c': 10.}
    assert s.update(baseline)['state'] == 'fitting'
    assert s.update(baseline)['state'] == 'baseline_ready'
    first = s.update({'a': 20., 'b': 0., 'c': 20.})
    assert first['eie']['signed']['raw'] == 0. and first['eie']['absolute']['raw'] == 1.
    assert abs(first['eie']['absolute']['value'] - .3) < 1e-12
    assert not first['iie_above']  # strict >, equality is not sufficient
    assert not first['eie']['signed']['ready']
    changed = {'a': 20., 'b': 0., 'c': 40.}
    assert s.update(changed)['iie_streak'] == 1
    assert s.update(changed)['iie_streak'] == 2
    assert s.update(None)['state'] == 'invalid'
    assert s.update(changed)['iie_streak'] == 1
    assert s.update(changed)['iie_streak'] == 2
    third = s.update(changed)
    assert third['iie_alarm'] and third['iie_new_alarm']
    fourth=s.update(changed)
    assert fourth['iie_alarm'] and not fourth['iie_new_alarm']
    assert s.baseline == baseline  # input growth never moves fixed baseline
    # Current-inclusive UCL must match its declared smoothed-observation window.
    vals = list(s.windows['absolute']); mu = sum(vals)/len(vals)
    import math
    sigma = math.sqrt(sum((v-mu)**2 for v in vals)/len(vals))
    expected = mu+p['ucl_L']*max(sigma,p['ucl_sigma_floor'])*math.sqrt(.3/1.7)
    assert abs(fourth['eie']['absolute']['ucl']-expected) < 1e-12
    out = copy.deepcopy(s); r = out.update(changed)
    assert math.isfinite(r['eie']['absolute']['ucl'])
    zero = SourceSignals(p); zero.update({'a':0.,'b':0.,'c':0.})
    assert len(zero.update({'a':0.,'b':0.,'c':0.})['floored_features']) == 3
    assert math.isfinite(zero.update(changed)['iie'])
    assert zero.update({'a':float('nan'),'b':0.,'c':0.})['state'] == 'invalid'
    # No threshold means calibration never emits an IIE alarm.
    assert not zero.update(changed)['iie_alarm']
    print('Metric checks passed: signed/absolute distinction, EWMA, causal fixed baseline, full UCL window, strict tau, k3, invalid reset, alarm edge, zero-floor, calibration disabled alarms.')


if __name__ == '__main__':
    check()
