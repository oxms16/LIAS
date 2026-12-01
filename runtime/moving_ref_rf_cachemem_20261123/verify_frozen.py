"""Check that only acquisition entry/configuration differs from the completed BIC90."""
import importlib.util
from design import HERE,ROOT,read,save,sha


def check():
    parent=ROOT/'moving_ref_rf_bic_20261123'
    expected=read(HERE/'parent_identity.json')
    assert expected==read(parent/'deployment_identity.json')
    assert all(sha(parent/name)==digest for name,digest in expected.items())
    allowed={'design.py','integration_protocol.json','preflight.py','run_technical.py','start_technical.sh'}
    assert all(sha(HERE/name)==digest for name,digest in expected.items() if name not in allowed)
    original,new=read(parent/'integration_protocol.json'),read(HERE/'integration_protocol.json')
    for key in ['stressors','shared_pressure_mask','private_cache_pressure_mask','candidate_features',
                'learning_samples','learning_beta','class_zero_rule','classification','sampling','stable_reference']:
        assert original[key]==new[key],key
    module_spec=importlib.util.spec_from_file_location('_parent_design',parent/'design.py')
    module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
    manifest=read(HERE/'case_manifest.json')
    assert manifest['planned_formal_runs']==36
    for app in ['moses','img-dnn']:
        module.APP_NAME=app
        rows=[case for case in manifest['cases'] if case['application']==app]
        assert len(rows)==18
        setup=original['evaluation'][app]
        for case in rows:
            kind='traffic_'+case['external']
            assert case['seed'] in setup['seeds'] and case['mode'] in ('B','I','C')
            rebuilt=module.bic_case(case['seed'],case['mode'],kind,setup['timing'],'supplement_cachemem')
            assert {k:v for k,v in case.items() if k not in ('ordinal','planned')}==rebuilt
    result=dict(passed=True,parent_sources_verified=True,
                controller_detector_sampler_RF_and_tau_identical=True,
                unchanged_parent_files=len(expected)-len(allowed),formal_cases=36,
                changed_entry_files=sorted(allowed))
    return result


if __name__=='__main__':
    result=check();save(HERE/'frozen_parent_verification.json',result);print(result)
