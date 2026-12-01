"""Freeze local baseline artifacts; no server activity or workload scheduling."""
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT=Path(__file__).resolve().parent


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    repositories={}
    for name in ['AI4System-OSML','Orchid']:
        repo=ROOT/'upstream'/name
        commit=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
        state=subprocess.check_output(['git','-C',str(repo),'status','--porcelain'],text=True).strip()
        assert not state,('Upstream modified',name,state)
        repositories[name]=dict(commit=commit,pristine=True)
    a=json.loads((ROOT/'osml_plus_offline_identity.json').read_text())
    b=json.loads((ROOT/'orchid_offline_identity.json').read_text())
    assert a['passed'] and b['status']=='offline_decision_engine_passed'
    files=[p for p in ROOT.iterdir() if p.is_file() and p.suffix in ('.py','.json','.md')
           and p.name not in ('local_manifest.json','baseline_registry.json')]
    files.extend(p for p in (ROOT/'osml_plus_models').rglob('*') if p.is_file())
    selected=ROOT/'upstream/AI4System-OSML'
    files.extend(selected/name for name in ['README.md','LICENSE'])
    files.extend(p for p in (selected/'OSML+_on_server_with_Intel_Xeon_E5_2697_v4').rglob('*')
                 if p.is_file() and '__pycache__' not in p.parts and
                 (p.suffix in ('.py','.md') or 'checkpoints' in p.parts))
    files.extend(p for p in (ROOT/'upstream/Orchid').iterdir() if p.is_file() and p.suffix in ('.py','.md'))
    registry=dict(hardware_started=False,server_modified=False,
        previous_VIIE_pause_preserved=True,
        candidates=[dict(name='OSML+',offline_passed=True,hardware_verified=False,
            implementation='actual_author_E5v4_A_B_C_pretrained_CPU_LLC_single_LC_evaluation',
            remaining=['real_telemetry_mapping_and_units','sampling_timing','hardware_closed_loop_qualification']),
            dict(name='Orchid',offline_passed=True,hardware_verified=False,replaces_after_qualification='OLPart',
            implementation='actual_author_CMAB_Pareto_multiversion_CPU_LLC_MBA_fixed100',
            remaining=['18_PMC_context_and_reward_specification','real_telemetry','hardware_closed_loop_qualification'])],
        proposed_comparison_methods=['Lias','PARTIES','CLITE','OSML+','Orchid'],upstream=repositories)
    (ROOT/'baseline_registry.json').write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    files.append(ROOT/'baseline_registry.json')
    files=sorted(set(files))
    manifest={p.relative_to(ROOT).as_posix():sha(p) for p in files}
    (ROOT/'local_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    archive=ROOT.parent/'modern_baselines_20261128_offline.zip'
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as out:
        for p in files+[ROOT/'local_manifest.json']:out.write(p,p.relative_to(ROOT).as_posix())
    print(json.dumps(dict(files=len(files),archive=str(archive),sha256=sha(archive),hardware_verified=False),ensure_ascii=False))


if __name__=='__main__':main()
