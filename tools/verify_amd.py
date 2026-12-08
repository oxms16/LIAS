"""Verify all AMD raw runs offline, with no SSH, root access or workload launch."""
import hashlib,json,shutil,sys,tarfile
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data/amd_portability_20261206'
RUNTIME=ROOT/'runtime/amd_portability_20261205/native_formal9_20261206_v2'
OUT=ROOT/'reproduced/amd_portability_20261206'
read=lambda p:json.loads(p.read_text(encoding='utf-8'))
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    provenance=read(ROOT/'provenance/amd_portability_20261206.json')
    for row in provenance['files']:
        path=ROOT/row['path'];assert sha(path)==row['sha256'],row['path']
    OUT.mkdir(parents=True,exist_ok=True)
    for name in read(RUNTIME/'source_manifest.json'):
        source=RUNTIME/name
        if not source.exists():source=RUNTIME/read(RUNTIME/'snapshot_file_map.json')[name]
        shutil.copyfile(source,OUT/name)
    shutil.copyfile(RUNTIME/'source_manifest.json',OUT/'source_manifest.json')
    (OUT/'audits').mkdir(exist_ok=True)
    for entry in read(DATA/'archives.json'):
        path=ROOT/entry['path'];assert sha(path)==entry['sha256']
        with tarfile.open(path,'r:gz') as archive:
            for member in archive.getmembers():
                assert member.isfile() or member.isdir()
                assert (OUT/member.name).resolve().is_relative_to(OUT.resolve())
            archive.extractall(OUT,filter='data')
    sys.path.insert(0,str(OUT))
    from formal_audit import audit_case
    from analyze_formal import summarize
    rows=[];vectors=[];labels=[];probabilities=[]
    for case in read(OUT/'plan.json')['cases']:
        expected=read(DATA/'audits'/(case['name']+'.json'))
        for rel,digest in expected['artifact_hashes'].items():assert sha(OUT/'runs'/case['name']/rel)==digest
        actual=audit_case(case)
        actual['artifact_hashes']={key.replace('\\','/'):value for key,value in actual['artifact_hashes'].items()}
        assert actual==expected,case['name']
        rows.append({k:v for k,v in actual.items() if k!='artifact_hashes'})
        for item in read(OUT/'runs'/case['name']/'RF_results.json'):
            vectors.append(item['input_vector']);labels.append(item['prediction']);probabilities.append(item['probabilities'])
        print('Verified '+case['name'],flush=True)
    result=summarize(rows);expected=read(DATA/'server_results.json')
    assert result['groups']==expected['groups'] and result['paired_vs_static']==expected['paired_vs_static']
    import pickle
    model_dir=ROOT/'runtime/amd_portability_20261205/collector_v2_20261206/offline_rf_20261206_v2'
    assert sha(model_dir/'model.pkl')==read(model_dir/'model_identity.json')['model_sha256']
    with (model_dir/'model.pkl').open('rb') as stream:model=pickle.load(stream)
    assert model.predict(vectors).tolist()==labels
    assert np.array_equal(model.predict_proba(vectors),probabilities)
    output=dict(passed=True,runs=len(rows),requests=sum(r['measurement_records'] for r in rows),
        all_BE_full_LC_overlap=all(r['BE_full_LC_overlap'] for r in rows),original_sklearn_RF_checks=len(vectors),
        groups=result['groups'],hardware_executed=False)
    (OUT/'verification.json').write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps(output,indent=2))


if __name__=='__main__':main()
