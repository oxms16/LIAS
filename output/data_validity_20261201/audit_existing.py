"""Read-only aggregation of recorded frames in manuscript evaluation batches."""
import gzip, json, subprocess
from pathlib import Path
W=Path(__file__).resolve().parents[2]
manifest=json.loads((W/'output/final_experiment_handoff_20261124/manifest.json').read_text(encoding='utf-8-sig'))
with gzip.open(W/'output/BC_revision_20261124/BC_evidence.json.gz', 'rt', encoding='utf-8') as source:
    bc=json.load(source)
folders={r['original_folder']: 'BC_E_F_primary' for r in manifest['mapping'] if r['kind']=='formal'}
for run in bc['runs']:folders[run['folder']]='BC_fixed_resource'
roots={
 'Login_B':'login_B_20261128_v1/runs/Login_B9_20261128/formal_watch',
 'F_new_three':'six_lc_df_20261124_v1/runs/DF63_20261124_v2/F_formal_watch',
 'D_fresh':'d_rf_adaptation_20261128_v1/runs/Fresh_D36_20261128/formal',
 'baselines':'modern_baselines_20261129_v5/runs/formal45_20261128_232420',
 'BIC90':'moving_ref_rf_bic_20261123/runs/evaluation_20261123_3471634e',
 'BIC36':'moving_ref_rf_cachemem_20261123/runs/supplement36_20261123_d8f2bc1e',
}
remote=r'''
import json,hashlib,collections,math
from pathlib import Path
base=Path('/home/zhaoanbang/lias_revision')
folders=FOLDERS
for family,root in ROOTS.items():
 for p in (base/root).rglob('frames.jsonl'):folders[str(p.parent)]=family
rows=[];missing=[]
for folder,family in sorted(folders.items()):
 p=Path(folder)/'frames.jsonl'
 if not p.exists():missing.append(folder);continue
 raw=p.read_bytes();c=collections.Counter();reason=collections.Counter()
 for line in raw.splitlines():
  if not line.strip():continue
  f=json.loads(line);c['recorded_frames']+=1
  # Only counter observation frames with an explicit interval quality flag.
  if not isinstance(f.get('valid'),bool) or not isinstance(f.get('full_interval'),bool):
   c['other_schema_frames']+=1;continue
  if not f['full_interval']:c['incomplete_frames']+=1;continue
  c['complete_frames']+=1
  c['invalid_complete_frames']+=not f['valid']
  active=f.get('eligible_roi') is True and not f.get('suppress_detector',False)
  if active:
   c['active_complete_frames']+=1;c['invalid_active_complete_frames']+=not f['valid']
  for name,e in f.get('events',{}).items():
   c['complete_event_observations']+=1
   if e.get('valid') is False:
    c['invalid_complete_event_observations']+=1
    count=e.get('count');runtime=e.get('runtime_percent')
    if count is None or not isinstance(count,(int,float)) or not math.isfinite(count):reason['missing_or_nonfinite_count']+=1
    elif count<0:reason['negative_count']+=1
    if runtime is not None and runtime<10:reason['runtime_below_10_percent']+=1
 rows.append({'family':family,'folder':folder,'sha256':hashlib.sha256(raw).hexdigest(),'counts':dict(c),'invalid_event_reasons':dict(reason)})
tot=collections.Counter();families={}
for r in rows:
 tot.update(r['counts']);families.setdefault(r['family'],collections.Counter()).update(r['counts'])
print(json.dumps({'scope':'Recorded complete intervals in selected manuscript formal evaluation batches; excludes profiling, technical checks, historical characterization and other-schema observations','run_folders':len(rows),'missing':missing,'total':dict(tot),'families':{k:dict(v) for k,v in families.items()},'runs':rows}))
'''.replace('FOLDERS',repr(folders)).replace('ROOTS',repr(roots))
r=subprocess.run(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=12','tpds','python3','-B','-'],input=remote.encode(),capture_output=True,check=True)
out=Path(__file__).parent/'formal_evaluation_validity.json';out.write_bytes(r.stdout)
d=json.loads(r.stdout);print(json.dumps({k:v for k,v in d.items() if k!='runs'},indent=2))
