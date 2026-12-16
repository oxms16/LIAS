"""Independent 6-way profiles. No evaluation samples or older 8-way tau reused."""
import hashlib
import json
import math
from pathlib import Path
from collections import defaultdict
from design import HERE,GRID,SEEDS,apps


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def rows(path):return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
def quantile(values,p=.95):
    values=sorted(values);at=(len(values)-1)*p;lo=math.floor(at);hi=math.ceil(at)
    return values[lo]+(values[hi]-values[lo])*(at-lo)


def verify_registered_config(plan,spec,config):
    path=plan.get('calibration_registry')
    if not path:raise ValueError('Six-way evaluation requires new calibration registry')
    registry=json.loads((HERE/path).read_text())
    record=registry['applications'][spec['name']]
    if not registry['passed'] or record['cores']!=3 or record['ways']!=6:
        raise ValueError('Calibration allocation mismatch')
    if sha(HERE/spec['config'])!=record['config_sha256']:
        raise ValueError('Frozen calibration config hash mismatch')
    if config['learning']['initial_tau']!=record['tau'] or record['evaluation_used']:
        raise ValueError('Invalid tau provenance')


def profile_observations(folder):
    folder=Path(folder);plan=json.loads((folder/'plan.json').read_text())
    if plan['phase']!='calibration' or len(plan['lcs'])!=1 or plan['events']:
        raise ValueError('Only separate constant-load calibration profiles accepted')
    app=plan['lcs'][0]['name'];qps=plan['calibration_level_qps'];seed=plan['seed']
    if qps not in GRID[app] or seed not in SEEDS:raise ValueError('Unplanned calibration input')
    if not json.loads((folder/'audit.json').read_text())['passed']:
        raise ValueError('Raw acquisition audit did not pass')
    signal=rows(folder/'signals.jsonl')
    values=[s['signals']['iie'] for s in signal if 40<=s['begin_seconds'] and s['end_seconds']<=88
            and s['signals'].get('state')=='observed' and s['signals']['ucl_ready'] and s['signals']['iie'] is not None]
    periods=[]
    for r in rows(folder/'reports.jsonl'):
        if not 42<=r['observed_seconds']<=88:continue
        fields=r['raw_report'].strip().splitlines()
        if len(fields)!=3 or not fields[1].startswith('RPS:'):raise ValueError('Unknown calibration report format')
        if int(fields[1][4:])>0:periods.append(int(fields[2])/1e6)
    fraction=sum(p<=10 for p in periods)/len(periods) if periods else 0.
    safe=len(values)>=20 and len(periods)>=20 and fraction>=.95
    return dict(application=app,qps=qps,seed=seed,values=values,periods=periods,
        compliant_fraction=fraction,safe=safe,folder=str(folder),
        plan_sha256=sha(folder/'plan.json'),frames_sha256=sha(folder/'frames.jsonl'),
        allocation={'cores':3,'ways':6},qos_ms=10,guard='IIE full intervals inside [40,88]; reports [42,88]')


def freeze(folders):
    grouped=defaultdict(list);evidence=[]
    if len(set(map(str,folders)))!=len(folders):raise ValueError('Duplicate profiles')
    for folder in folders:
        r=profile_observations(folder);grouped[(r['application'],r['qps'])].append(r);evidence.append(r)
    records={}
    output=HERE/'calibration';output.mkdir(exist_ok=True)
    config_dir=output/'configs';config_dir.mkdir(exist_ok=True)
    for app in apps():
        name=app['name'];safe=[]
        for qps in GRID[name]:
            group=grouped[(name,qps)]
            if len(group)!=2 or {r['seed'] for r in group}!=set(SEEDS):raise ValueError('Missing predeclared repetitions')
            if all(r['safe'] for r in group):safe.append(qps)
        if not safe:raise ValueError('No qualifying calibration level for '+name)
        selected=max(safe)
        if selected<app['low_qps']:raise ValueError('Planned starting QPS exceeds calibrated safe level')
        values=[v for r in grouped[(name,selected)] for v in r['values']]
        tau=quantile(values)
        config=json.loads((HERE/app['config']).read_text())
        config.update(model_path=None,model_sha256=None,rf_features=[])
        config['resources'].update(initial_cores=3,max_cores=3,initial_ways=6,max_ways=6)
        config['learning']['initial_tau']=tau
        path=config_dir/(name+'.json');path.write_text(json.dumps(config,indent=2)+'\n')
        records[name]=dict(cores=3,ways=6,selected_qps=selected,safe_tested_qps=safe,tau=tau,
            samples=len(values),evaluation_used=False,config_path=str(path.relative_to(HERE)),config_sha256=sha(path))
    result=dict(passed=True,applications=records,evidence=evidence,
        rule='Highest tested QPS passing both repeats: >=20 valid IIE, >=20 nonempty sampled reports, >=95% <=10ms; pooled IIE P95',
        profile_alarm_threshold_role='Placeholder zero only; profile alarm flags are not evaluation outcomes')
    (output/'registry.json').write_text(json.dumps(result,indent=2)+'\n')
    # Bind technical/evaluation to content-addressed new 6-way configs.
    for name in ('technical_three_lc_normal','three_lc_qps_up_down'):
        path=HERE/'plans'/(name+'.json');plan=json.loads(path.read_text())
        for s in plan['lcs']:s['config']=records[s['name']]['config_path']
        path.write_text(json.dumps(plan,indent=2)+'\n')
    return result
