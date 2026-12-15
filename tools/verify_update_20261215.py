"""Verify publication identity and recorded metric arithmetic; never runs hardware."""
from collections import defaultdict
from pathlib import Path
import csv, hashlib, json, math, tarfile

ROOT=Path(__file__).resolve().parents[1]
def read(p): return json.loads((ROOT/p).read_text(encoding='utf-8-sig'))
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def close(a,b): assert math.isclose(float(a),float(b),rel_tol=1e-10,abs_tol=1e-10),(a,b)

def main():
    manifest=read('provenance/experiment_update_20261215.json')
    members_checked=0; selected={}; source_data={}
    for r in manifest['records']:
        p=ROOT/r['path']; assert p.stat().st_size==r['bytes']; assert digest(p)==r['sha256'],r['path']
        if 'members' in r:
            expected={x['path']:x for x in r['members']}; seen=set()
            with tarfile.open(p) as t:
                for m in t:
                    assert m.isfile() and m.name in expected and m.name not in seen,m.name
                    assert not m.name.startswith('/') and '..' not in Path(m.name).parts
                    h=hashlib.sha256(); stream=t.extractfile(m); data=[]
                    retain=m.name.endswith(('batch_status.json','qos_throughput.json','local_verification.json'))
                    for b in iter(lambda:stream.read(1024*1024),b''):
                        h.update(b)
                        if retain:data.append(b)
                    assert h.hexdigest()==expected[m.name]['sha256'],m.name
                    assert m.size==expected[m.name]['bytes'];seen.add(m.name);members_checked+=1
                    if retain:selected[(r['path'],m.name)]=json.loads(b''.join(data))
            assert seen==set(expected)
    inventory=read('runtime/completed_experiments_20261215/member_sha256.json')
    with tarfile.open(ROOT/'runtime/completed_experiments_20261215/original_sources.tar.gz') as t:
        actual={}
        for m in t:
            assert m.isfile() and not m.name.startswith('/') and '..' not in Path(m.name).parts
            data=t.extractfile(m).read();actual[m.name]=hashlib.sha256(data).hexdigest()
    assert actual=={r['path']:r['sha256'] for r in inventory}
    assert {'d4f4f844f447e403f71cf32dd0097b91d03e351e1b3b42bdd356cf580ff77951',
            '735b0fd882d0fab9dbfa7e9774119ce65716c85010c9b04787df358b8d5a6f49'} <= set(actual.values())
    # Match all 30 CSV pairs to the published latency observations.
    base=ROOT/'data/baseline_comparison_six_lc_20261215'
    with (base/'latency_periods.csv').open(encoding='utf-8-sig',newline='') as f: periods=list(csv.DictReader(f))
    with (base/'qos_be_metrics.csv').open(encoding='utf-8-sig',newline='') as f: metrics=list(csv.DictReader(f))
    grouped=defaultdict(list)
    for r in periods:
        close(float(r['p99_ms'])/float(r['qos_ms']),r['p99_over_qos'])
        grouped[r['application'],r['method']].append(r)
    assert len(grouped)==len(metrics)==30
    for r in metrics:
        ps=grouped[r['application'],r['method']];assert len(ps)==int(r['periods'])
        count=sum(float(p['p99_ms'])>float(p['qos_ms']) for p in ps)
        assert count==int(r['violations']);close(100*count/len(ps),r['periodic_qos_violation_pct'])
        close(float(r['compliant_be_instructions'])/float(r['scheduled_pressure_seconds'])/1e9,r['compliant_be_gips'])
    with (base/'prior_inputs/figure14_metrics.csv').open(encoding='utf-8-sig',newline='') as f: prior={(r['application'],r['method']):r for r in csv.DictReader(f)}
    changed=[]
    for r in metrics:
        old=prior[r['application'],r['method']]
        if any(not math.isclose(float(r[k]),float(old[k]),rel_tol=1e-12,abs_tol=1e-12) for k in r if k not in ('application','method')):
            changed.append((r['application'],r['method']))
    assert set(changed)=={('Img-dnn','Lias'),('SPECjbb','Lias')}
    loops=[]
    for (archive,name),d in selected.items():
        if archive.endswith('rf_adaptation/original_evidence.tar.gz') and name.endswith('closedloop/raw/qos_throughput.json'):
            app={'specjbb':'SPECjbb','img-dnn':'Img-dnn'}[d['application']]
            row=next(r for r in metrics if r['application']==app and r['method']=='Lias')
            ps=d['periods'];qos=float(row['qos_ms']);good=[s for s in d['BE_worker_samples'] if s['valid'] and s['LC_P99_ms']<=qos]
            assert len(ps)==int(row['periods']); assert sum(p['p99_ms']>qos for p in ps)==int(row['violations'])
            close(math.fsum(s['instructions'] for s in good),row['compliant_be_instructions'])
            close(math.fsum(s['IPC'] for s in good),row['compliant_be_cumulative_ipc']);loops.append(app)
    assert set(loops)=={'Img-dnn','SPECjbb'}
    dynamic=[d for (a,n),d in selected.items() if a.startswith('data/dynamic_lc_be_') and n=='batch_status.json']
    assert len(dynamic)==1 and dynamic[0]['state']=='complete' and len(dynamic[0]['cases'])==48
    paired=read('data/be_fm_sc_paired_20261215/completed_status.json')
    assert paired['state']=='complete' and paired['completed']==paired['planned']==6 and len(paired['cases'])==6
    tasks=0
    for c in paired['cases'].values():
        for d in c['tasks'].values():
            assert d['state']['ExitCode']==0;close(d['work_units']/d['wall_seconds'],d['throughput']);tasks+=1
    sampling=read('data/sampling_interval_closedloop_20261215/corrected_metrics.json')
    assert len(sampling['runs'])==15 and sampling['figure14_equivalence'] is False
    assert sorted({r['interval_ms'] for r in sampling['runs']})==[250,500,1000,2000,4000]
    for r in sampling['runs']: close(100*r['violated_periods']/r['periods'],r['periodic_qos_violation_pct'])
    formal=read('data/sampling_interval_closedloop_20261215/server_completion_verification.json')['status']
    assert formal['completed']==formal['planned']==15 and formal['status']=='complete'
    amd=read('data/amd_sixteen_core_development_20261215/verification.json')
    assert amd['passed'] and amd['cases']==9 and amd['requests']==4031999
    print(json.dumps(dict(passed=True,publication_records=len(manifest['records']),evidence_members=members_checked,server_source_files=len(actual),baseline_pairs=len(metrics),adapted_RF_loops=loops,dynamic_cases=48,paired_BE_cases=6,paired_BE_tasks=tasks,sampling_formal_cases=15,AMD_development_cases=9,hardware_executed=False),indent=2))

if __name__=='__main__':main()
