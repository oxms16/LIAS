"""Supplement qualified raw LC/controller audit with full-work FM checks."""
import math
from pathlib import Path
import re
import sys
from common_io import BASE,read,sha,save
from productive_BE import ITEMSETS
import audit_batch


def main():
    audit_batch.main()
    assets=(BASE/'assets_freqmine').resolve()
    assert sha(assets/'inst/amd64-linux.gcc/bin/freqmine')=='de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824'
    assert sha(assets/'run/webdocs_250k.dat')=='18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce'
    if '--check-ready' in sys.argv:
        assert 'cpuset' in Path('/sys/fs/cgroup/cgroup.subtree_control').read_text().split()
        print('FM READY: original assets/paths verified; privileged cpuset+10s startup gate still pending')
        return
    case=read(BASE/'plan.json')['cases'][0];out=BASE/'runs'/case['name']
    admin=read(out/'admin_result.json');work=read(out/'BE_work.json')
    assert admin['passed'] and admin['cleanup_passed'] and admin['root_schemata_unchanged']
    assert read(out/'BE_startup_check.json')['passed']
    log=(out/'BE.log').read_text()
    assert re.findall(r'^transaction number is (\d+)\s*$',log,re.M)==['250000']
    assert [int(line) for line in log.splitlines() if re.fullmatch(r'\d+',line)]==ITEMSETS
    matches=re.findall(r'^LIAS_FM_METRICS (\{.*\})$',log,re.M);assert len(matches)==1
    metrics=__import__('json').loads(matches[0]);assert metrics['exit_code']==0
    seconds=(metrics['end_monotonic_ns']-metrics['begin_monotonic_ns'])/1e9
    assert math.isclose(seconds,metrics['wall_seconds'],abs_tol=1e-8)
    assert math.isclose(work['wall_seconds'],seconds,abs_tol=1e-8)
    assert math.isclose(work['throughput'],250000/seconds,rel_tol=1e-12)
    assert work['LC_ROI_overlap_seconds']>0 and work['BE_overlap_fraction']<=1
    observations=read(out/'BE_observations.json');thread_peak=0
    exe=str(assets/'inst/amd64-linux.gcc/bin/freqmine')
    for row in observations:
        assert set(row['cpuset_cpus'])<={46,47} and row['cpuset_cpus']
        for task in row['tasks']:
            assert task['allowed_cpus'] and set(task['allowed_cpus'])<=set(row['cpuset_cpus'])
        thread_peak=max(thread_peak,sum(task['executable']==exe for task in row['tasks']))
    assert thread_peak==2
    dynamic=sum(action['BE_running'] and any(task['executable']==exe for task in action['BE_tasks']) for action in admin['actions'])
    assert dynamic==admin['BE_dynamic_updates_while_live']
    raw=read(BASE/'batch_qualification.json')
    record=dict(passed=True,real_BE_qualified=dynamic>=1,BE_transactions=250000,BE_wall_seconds=seconds,
        BE_throughput_transactions_per_second=250000/seconds,BE_threads=2,BE_dynamic_updates_while_live=dynamic,
        BE_LC_overlap_fraction=work['BE_overlap_fraction'],itemset_counts_verified=True,
        counter_triggered_closedloop_qualified=raw['counter_triggered_closedloop_qualified'],
        source_manifest_sha256=sha(BASE/'source_manifest.json'),formal_evaluation_started=False,
        hashes={str(p.relative_to(BASE)):sha(p) for p in out.rglob('*') if p.is_file()})
    save(BASE/'real_BE_qualification.json',record)
    print(__import__('json').dumps({k:v for k,v in record.items() if k!='hashes'},indent=2))


if __name__=='__main__':main()
