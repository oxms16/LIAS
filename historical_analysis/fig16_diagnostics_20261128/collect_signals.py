"""Collect derived detector traces for the existing controlled evaluations."""
import argparse
import hashlib
import json
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

p = argparse.ArgumentParser()
p.add_argument('--source', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
a = p.parse_args()
reference = json.loads((a.source/'summary_input_126.json').read_text(encoding='utf-8'))
selected = {r['case']: r for r in reference['runs'] if r['mode']=='C' and r['input'] in ['qps','qps_cpu','qps_cache','qps_memory']}
assert len(selected)==36
expected = {}
for archive in ['source_reports.tar.gz','source_supplement36.tar.gz']:
    with tarfile.open(a.source/archive) as tf:
        summaries=[]
        for m in tf.getmembers():
            if m.isfile() and m.name.endswith('/summary.json'):
                blob=tf.extractfile(m).read()
                summaries.append((m.name,blob,json.loads(blob)))
        roots={}
        for name,blob,s in summaries:
            for rf in s['RF_predictions']:
                roots.setdefault(s['case']['application'],str(PurePosixPath(rf['folder']).parent.parent))
        for name,blob,s in summaries:
            case=s['case']['id']
            if case not in selected: continue
            app=s['case']['application']
            folder=str(PurePosixPath(s['RF_predictions'][0]['folder']).parent) if s['RF_predictions'] else roots[app]+'/'+case
            expected[case]={'folder':folder,'summary_sha256':hashlib.sha256(blob).hexdigest(),
                            'application':app,'input':selected[case]['input'],'seed':selected[case]['seed']}
assert len(expected)==36

remote=r'''
import json,hashlib,sys
from pathlib import Path
expected=json.loads(PAYLOAD)
out=[]
for case,e in sorted(expected.items()):
 root=Path(e['folder']); blob=(root/'summary.json').read_bytes()
 assert hashlib.sha256(blob).hexdigest()==e['summary_sha256'],case
 s=json.loads(blob); assert s['status']=='passed' and s['case']['id']==case
 begin=s['roi_seconds']; end=s['LC_exit_seconds']
 raw=(root/'frames.jsonl').read_bytes(); rows=[]; processed=0
 for line in raw.splitlines():
  f=json.loads(line)
  if f['kind']!='main' or not begin<=f['observed_seconds']<=end:continue
  common=f.get('signals',{}); joint=f.get('joint',{}); policy=joint.get('policy',f.get('half_policy',{}))
  original=f.get('source_detectors',{}).get('original10',{})
  aux=f.get('source_detectors',{}).get('stall2_per_instruction',{})
  half=f.get('half_iie',{})
  if common or policy: processed+=1
  rows.append(dict(time_s=f['observed_seconds']-begin,end_s=f['end_seconds']-begin,
    dt_s=f['interval_seconds'],valid=f['valid'],full=f['full_interval'],suppressed=f.get('suppress_detector',False),
    eie=original.get('value',common.get('eie')),ucl=original.get('ucl',common.get('ucl')),
    eie_alarm=bool(original.get('alarm',False)),eie_new=bool(original.get('new_alarm',False)),
    aux=aux.get('value'),aux_ucl=aux.get('ucl'),aux_alarm=bool(aux.get('alarm',False)),aux_new=bool(aux.get('new_alarm',False)),
    iie=policy.get('value',half.get('iie',common.get('iie'))),tau=policy.get('threshold'),
    iie_ready=bool(policy.get('ready',False)),iie_alarm=bool(policy.get('alarm',False)),
    phase=policy.get('phase'),tau_after=policy.get('tau_after')))
 assert rows and processed>100,case
 out.append(dict(case=case,application=e['application'],input=e['input'],seed=e['seed'],
  source_summary_sha256=e['summary_sha256'],source_frames_sha256=hashlib.sha256(raw).hexdigest(),
  recorded_main_frames=len(rows),detector_or_policy_frames=processed,roi_seconds=begin,
  duration_s=end-begin,rows=rows))
print(json.dumps(dict(runs=out,checks=dict(runs=len(out),all_summary_hashes_match=True,
 raw_PC_values_exported=False,source='recorded runtime detector and policy outputs'))))
'''
remote=remote.replace('PAYLOAD',repr(json.dumps(expected)))
r=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=15','tpds','python3 -'],
                 input=remote,text=True,encoding='utf-8',capture_output=True,timeout=180)
if r.returncode: raise RuntimeError(r.stderr[-2500:])
d=json.loads(r.stdout); assert len(d['runs'])==36
a.out.write_text(json.dumps(d,ensure_ascii=False),encoding='utf-8')
print(json.dumps({'runs':36,'derived_rows':sum(len(r['rows']) for r in d['runs']),
                  'summary_hashes_match':True,'output_bytes':a.out.stat().st_size}))
