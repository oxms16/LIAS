"""Generate editable Linux/Docker experiment plans; generation has no hardware I/O."""
import argparse
import copy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = '/home/OSML_Artifact/apps/tailbench-v0.9'


def participant(name, cpus, mask, config=None, **kw):
    return dict(name=name, cpus=cpus, mask=mask, mems='0', config=config, **kw)


def plans():
    x = participant('xapian', '0-2', 'ff', 'configs/xapian.json',
                    container='xapian', root=ROOT+'/xapian', executable='xapian_integrated',
                    low_qps=600, high_qps=1800, threads=10)
    m = participant('moses', '3-5', 'ff00', 'configs/moses.json',
                    container='moses', root=ROOT+'/moses', executable='moses_integrated',
                    low_qps=100, high_qps=400, threads=5)
    base = dict(schema=1, duration_seconds=200, warmup_seconds=25, seed=7051,
                cache_domain=0, minimum_runtime_percent=10., pmu_mux_ms=1,
                reference_rule='counter-only', readiness_deadline_seconds=55,
                reuse_resctrl_groups=['COS1','COS2','COS3'],
                global_lock='/var/lock/lias-hardware.lock',
                purpose='fixed-resource detection; no resource adaptation',
                evaluation_window_seconds=15, lcs=[x, m], workers=[], events=[])
    base['stress_image'] = 'sha256:49ff579f8e5640018a246f2066cacbbf07a6a4389ee4e63bf4bb33cc3ef806f4'
    qps = copy.deepcopy(base)
    qps['events'] = [dict(at=60, kind='qps', target='xapian', value=1800),
                     dict(at=120, kind='qps', target='moses', value=400)]
    result = {'two_lc_qps': qps}
    for kind in ('cpu', 'cache', 'memory'):
        p = copy.deepcopy(base)
        p['workers'] = [participant('pressure', '6-7', 'f0000', kind=kind)]
        p['events'] = [dict(at=60, kind='start', target='pressure'),
                       dict(at=150, kind='stop', target='pressure')]
        result['two_lc_'+kind] = p
    p = copy.deepcopy(base)
    p['lcs'] = [copy.deepcopy(x)]
    p['workers'] = [participant('FM', '3-4', 'f00', kind='FM'),
                    participant('SC', '5-6', 'f000', kind='SC')]
    p['events'] = [dict(at=60, kind='start', target='FM'), dict(at=60, kind='start', target='SC'),
                   dict(at=150, kind='stop', target='FM'), dict(at=150, kind='stop', target='SC')]
    result['one_lc_two_be'] = p
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=HERE/'plans')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for name, plan in plans().items():
        (args.output/(name+'.json')).write_text(json.dumps(plan, indent=2)+'\n', encoding='utf-8')
    print(args.output)
