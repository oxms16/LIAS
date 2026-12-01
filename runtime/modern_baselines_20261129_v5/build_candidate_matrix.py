"""Prepare a future matrix; importing/running this never starts an experiment."""
import importlib.util
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def main():
    path=ROOT.parent/'external_baselines_20261128/design.py'
    spec=importlib.util.spec_from_file_location('paused_VIIE_design',path)
    design=importlib.util.module_from_spec(spec);spec.loader.exec_module(design)
    templates=[row for row in design.build() if row['method']=='Lias']
    methods=['Lias','PARTIES','CLITE','OSML+','Orchid']
    rows=[]
    for template in templates:
        for method in methods:
            row=dict(template)
            row.update(method=method,id=f'{row["application"]}_{row["scenario"]}_{method}_s{row["seed"]}',
                       readiness='candidate_only_requires_new_telemetry_and_hardware_qualification')
            rows.append(row)
    assert len(rows)==135 and sum(r['seed']==7601 for r in rows)==45
    result=dict(hardware_started=False,methods=methods,
                replacement=dict(OLPart='Orchid_after_hardware_qualification'),
                additional_method='OSML+',first_seed_candidate_runs=45,
                three_seed_candidate_runs=135,previous_paused_matrix_unchanged=True,cases=rows)
    (ROOT/'candidate_matrix.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='cases'},ensure_ascii=False))


if __name__=='__main__':main()
