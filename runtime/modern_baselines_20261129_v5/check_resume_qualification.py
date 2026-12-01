"""Resume selection and provenance gates only; never contacts hardware/server."""
import json
import tempfile
from pathlib import Path
from resume_qualification import ROOT,technical_plan,semantic,accepted_old,validate_refs,required_refs,resolve_reference_source

def write(path,value):path.write_text(json.dumps(value))

def main():
    reused,remaining=technical_plan(json.loads((ROOT/'candidate_matrix.json').read_text()))
    assert [r['method'] for r in reused]==['Lias','PARTIES','CLITE']
    assert all(r['application']=='xapian' for r in reused)
    assert [(r['application'],r['method']) for r in remaining[:2]]==[('xapian','OSML+'),('xapian','Orchid')]
    assert len(remaining)==12 and len({r['id'] for r in reused+remaining})==15
    specs=json.loads((ROOT/'app_specs.json').read_text());refs={k:1. for k in required_refs(specs)}
    assert len(refs)==9;validate_refs(refs,specs)
    for invalid in [{},dict(refs,**{next(iter(refs)):0.}),dict(refs,**{next(iter(refs)):float('nan')})]:
        try:validate_refs(invalid,specs)
        except ValueError:pass
        else:raise AssertionError('Invalid references accepted')
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp);c=dict(reused[0]);stored=dict(c)
        stored['qps_trace']=[[0,c['qps_trace'][0][1]]]+[[c['precondition_seconds']+t,q] for t,q in c['qps_trace'][1:]]
        write(folder/'case.json',stored);write(folder/'summary.json',{'status':'failed'})
        write(folder/'restoration.json',{'passed':True,'cleanup_errors':[]})
        try:accepted_old(folder,c)
        except ValueError:pass
        else:raise AssertionError('Failed technical case reused')
        write(folder/'summary.json',{'status':'passed'});accepted_old(folder,c)
        stored['qps_trace'][-1][1]+=1;write(folder/'case.json',stored)
        try:accepted_old(folder,c)
        except AssertionError:pass
        else:raise AssertionError('Changed input reused')
        a=folder/'job_a';b=folder/'job_b';a.mkdir();b.mkdir();(a/'isolated_xapian_q600').mkdir()
        write(b/'reference_reuse.json',{'source':str(a)})
        assert resolve_reference_source(b,'isolated_xapian_q600')==a/'isolated_xapian_q600'
    print(json.dumps(dict(passed=True,hardware_started=False,reused_cases=3,new_cases=12,
        checks=['only_three_passed_legacy_reused','targeted_OSML_first','Orchid_second','fifteen_unique_cases',
                'nine_matching_positive_finite_references','failed_case_rejected','changed_input_rejected',
                'reference_source_chain_resolved']),indent=2))

if __name__=='__main__':main()
