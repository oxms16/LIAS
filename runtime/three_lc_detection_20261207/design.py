"""User-approved 3-core/6-way plan, independent profiles and no external pressure."""
import copy
import json
from pathlib import Path
HERE=Path(__file__).resolve().parent
APPROOT='/home/OSML_Artifact/apps/tailbench-v0.9'
SEEDS=(7151,7153)
GRID={'xapian':[600,1200],'moses':[100,200],'img-dnn':[600,1200]}


def apps():
    return [dict(name=name,container=name,cpus=cpu,mask=mask,mems='0',config='configs/'+name+'.json',
        root=APPROOT+'/'+name,executable=name+'_integrated',low_qps=low,high_qps=high,threads=threads)
        for name,cpu,mask,low,high,threads in [('xapian','0-2','3f',600,1800,10),
            ('moses','3-5','fc0',100,400,5),('img-dnn','6-8','3f000',600,1800,10)]]


def base():
    return dict(schema=1,phase='calibration',duration_seconds=90,warmup_seconds=25,seed=7151,
        cache_domain=0,minimum_runtime_percent=10.,pmu_mux_ms=1,reference_rule='counter-only',
        readiness_deadline_seconds=55,reuse_resctrl_groups=['COS1','COS2','COS3'],
        global_lock='/var/lock/lias-hardware.lock',
        purpose='Three-LC fixed-resource detection; no external pressure or resource adaptation',
        evaluation_window_seconds=15,lcs=apps(),workers=[],events=[])


def all_plans():
    result={}
    for app in apps():
        for qps in GRID[app['name']]:
            for seed in SEEDS:
                p=base();p['lcs']=[copy.deepcopy(app)];p['lcs'][0]['low_qps']=qps;p['seed']=seed
                p['calibration_level_qps']=qps
                result[f"profile_{app['name']}_q{qps}_s{seed}"]=p
    technical=base();technical.update(phase='technical',duration_seconds=80,seed=7191,
        calibration_registry='calibration/registry.json')
    result['technical_three_lc_normal']=technical
    evaluation=base();evaluation.update(phase='evaluation',duration_seconds=420,seed=7051,
        calibration_registry='calibration/registry.json')
    for index,app in enumerate(evaluation['lcs']):
        start=60+90*index
        evaluation['events'] += [dict(at=start,kind='qps',target=app['name'],value=app['high_qps'],role='individual_up'),
            dict(at=start+30,kind='qps',target=app['name'],value=app['low_qps'],role='individual_down')]
    for role,at,value in [('joint_up',330,'high_qps'),('joint_down',360,'low_qps')]:
        for app in evaluation['lcs']:
            evaluation['events'].append(dict(at=at,kind='qps',target=app['name'],value=app[value],role=role))
    result['three_lc_qps_up_down']=evaluation
    return result


if __name__=='__main__':
    root=HERE/'plans';root.mkdir(exist_ok=True)
    for name,p in all_plans().items():(root/(name+'.json')).write_text(json.dumps(p,indent=2)+'\n')
    print(root)
