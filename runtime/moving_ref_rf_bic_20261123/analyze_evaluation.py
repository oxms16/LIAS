"""Pair all 90 new B/I/C runs by application, input and seed."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import median


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def metric(row):
    case=row['case']
    start=row['roi_seconds']
    end=row['LC_exit_seconds']
    cores=3
    core_seconds=0.
    for action in row['actions']:
        core_seconds += cores*(action['verified_seconds']-start)
        cores=action['to_cores']
        start=action['verified_seconds']
    core_seconds += cores*(end-start)
    return dict(case=case['id'],application=case['application'],input=case['external'],
                traffic=case['traffic'],seed=case['seed'],mode=case['mode'],
                p99_ms=row['pooled_p99_ms'],violation_ratio_10ms=row['high_violation_ratio_10ms'],
                allocated_core_seconds=core_seconds,RF_calls=row['RF_calls'],actions=len(row['actions']),
                requests=row['requests'])


def analyze(parent):
    assert read(parent/'complete.json')['passed']
    rows=[]
    for app, count in [('xapian',36),('moses',27),('img-dnn',27)]:
        folder=parent/app
        assert read(folder/'batch_summary.json')['all_passed']
        assert read(folder/'independent_raw_audit_v2.json')['passed']
        cases=read(folder/'protocol.json')['cases']
        assert len(cases)==count
        for case in cases:
            summary=read(folder/case['id']/'summary.json')
            assert summary['status']=='passed' and all(summary['checks'].values())
            rows.append(metric(summary))
    assert len(rows)==90
    grouped=defaultdict(dict)
    for row in rows:
        key=(row['application'],row['input'],row['traffic'],row['seed'])
        assert row['mode'] not in grouped[key]
        grouped[key][row['mode']]=row
    pairs=[]
    for key, variants in grouped.items():
        assert set(variants)=={'B','I','C'}
        for baseline in ('B','I'):
            a,b=variants[baseline],variants['C']
            pairs.append(dict(application=key[0],input=key[1],traffic=key[2],seed=key[3],
                              baseline=baseline,baseline_case=a['case'],C_case=b['case'],
                              p99_change_percent=100*(b['p99_ms']/a['p99_ms']-1),
                              violation_change_pp=100*(b['violation_ratio_10ms']-a['violation_ratio_10ms']),
                              core_seconds_change_percent=100*(b['allocated_core_seconds']/a['allocated_core_seconds']-1)))
    summaries=[]
    for app in ('xapian','moses','img-dnn'):
        for baseline in ('B','I'):
            group=[row for row in pairs if row['application']==app and row['baseline']==baseline]
            summaries.append(dict(application=app,baseline=baseline,pairs=len(group),
                                  C_lower_p99=sum(row['p99_change_percent']<0 for row in group),
                                  median_p99_change_percent=median(row['p99_change_percent'] for row in group),
                                  median_violation_change_pp=median(row['violation_change_pp'] for row in group),
                                  median_core_seconds_change_percent=median(row['core_seconds_change_percent'] for row in group)))
    return dict(runs=rows,pairs=pairs,summaries=summaries)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('parent',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    result=analyze(args.parent.resolve())
    assert not args.out.exists()
    args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps(result['summaries'],ensure_ascii=False,indent=2))
