"""Offline eligibility/selection/identity checks; never imports hardware backends."""
import json
import tempfile
from pathlib import Path
from formal_phase import formal_cases,eligibility,source_identity,ROOT

def write(path,value):path.write_text(json.dumps(value))

def main():
    cases=formal_cases(json.loads((ROOT/'candidate_matrix.json').read_text()))
    assert len(cases)==45 and {c['seed'] for c in cases}=={7601}
    assert [c['ordinal'] for c in cases]==list(range(1,46))
    with tempfile.TemporaryDirectory() as folder:
        p=Path(folder);assert eligibility(p,False)=='waiting'
        write(p/'status.json',{'state':'failed'});assert eligibility(p,False)=='failed'
        write(p/'status.json',{'state':'technical_complete'})
        write(p/'technical_qualification.json',{'passed':False,'hardware_verified':True})
        assert eligibility(p,False)=='waiting'
        receipt={'passed':True,'hardware_verified':True,'reference':{'LC:test:600':1.2}}
        write(p/'technical_qualification.json',receipt)
        assert eligibility(p,False)=='failed'
        write(p/'isolated_reference.json',{'LC:test:600':2.});assert eligibility(p,False)=='failed'
        write(p/'isolated_reference.json',receipt['reference'])
        assert eligibility(p,True)=='waiting' and eligibility(p,False)=='ready'
        (p/'models').mkdir();(p/'models/a.npz').write_bytes(b'source')
        (p/'test.py').write_text('x=1')
        first=source_identity(p);(p/'runs').mkdir();(p/'runs/progress.py').write_text('dynamic')
        assert source_identity(p)==first
        (p/'test.py').write_text('x=2');assert source_identity(p)!=first
    print(json.dumps(dict(passed=True,hardware_started=False,formal_cases=45,
        checks=['first_seed_only','ordinal_pairs','failed_prerequisite_blocks','unpassed_receipt_blocks',
                'missing_reference_blocks','reference_mismatch_blocks','parent_must_exit',
                'static_source_mutation_detected','dynamic_runs_excluded']),indent=2))

if __name__=='__main__':main()
