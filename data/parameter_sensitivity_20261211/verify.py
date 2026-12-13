"""Read-only evidence checks and reproducible run-index export; standard library."""
import csv,gzip,hashlib,json
from collections import Counter
from pathlib import Path
HERE=Path(__file__).resolve().parent
records=[]
for batch,total in [('original60',60),('supplementary_rf30',30)]:
 d=json.loads(gzip.decompress((HERE/batch/'evidence.json.gz').read_bytes()))
 assert d['status']['status']=='complete' and len(d['runs'])==total
 assert len({r['case'] for r in d['runs']})==total
 assert d['pmu_restoration']['passed']
 if batch=='original60':
  assert Counter(r['files']['case.json']['event_type'] for r in d['runs'])==dict(QPS=20,cpu=10,memory=10,cache=10,BE=10)
  assert hashlib.sha256(d['source'].encode()).hexdigest()==d['source_sha256']
 else:assert {r['files']['case.json']['seed'] for r in d['runs']}==set(range(8201,8231))
 for r in d['runs']:
  f=r['files'];c=f['case.json']
  assert f['summary.json']['status']=='passed' and f['audit.json']['passed'] and f['restoration.json']['passed']
  assert not f['actions.json'] and not f['RF_results.json']
  if batch=='original60':
   assert f['paired_coverage_audit.json']['passed']
   if c['event_type']!='QPS':assert 'pressure_ready.json' in f
   samples=[]
  else:
   assert f['negative_RF_qualification.json']['passed']
   samples=f['offline_RF_samples.json'];assert len(samples)>=12
   for s in samples:
    assert s['RF_features']==d['model_identity']['RF_features'] and len(s['input_vector'])==10
  records.append(dict(batch=batch,case=r['case'],seed=c['seed'],event_type=c.get('event_type','no_pressure'),frames=len(f['frames.jsonl']),RF_samples=len(samples),RF_class_counts=json.dumps(dict(Counter(s['prediction'] for s in samples))),raw_source=r.get('folder',r.get('raw','')),review_source=r.get('review','')))
with (HERE/'run_index.csv').open('w',newline='',encoding='utf-8') as out:
 w=csv.DictWriter(out,fieldnames=list(records[0]),lineterminator="\n");w.writeheader();w.writerows(records)
p=HERE/'SHA256SUMS.json'
if p.exists():
 for name,digest in json.loads(p.read_text()).items():assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==digest,name
print(json.dumps(dict(passed=True,formal_runs=len(records),original60=60,supplementary_RF30=30,RF_samples=sum(r['RF_samples'] for r in records))))
