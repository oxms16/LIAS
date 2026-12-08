"""Read-only preflight; build one pinned readiness record, launch no benchmark."""
import argparse
import os
from pathlib import Path
import shutil
import sys
import numpy as np
from common_io import BASE,read,sha,save


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--build',action='store_true');parser.add_argument('--check',action='store_true');args=parser.parse_args()
    assert args.build != args.check
    for name,digest in read(BASE/'source_manifest.json').items():assert sha(BASE/name)==digest,name
    gate=read(BASE/'formal_offline_qualification.json');assert gate['passed'] and gate['source_manifest_sha256']==sha(BASE/'source_manifest.json')
    parent=BASE.parent/'native_realbe_technical_20261206'
    prior=read(parent/'real_BE_qualification.json')
    assert prior['passed'] and prior['real_BE_qualified'] and prior['counter_triggered_closedloop_qualified']
    assert np.__version__=='2.2.6' and sys.version_info[:2]==(3,10)
    assert 'AuthenticAMD' in Path('/proc/cpuinfo').read_text()
    assert Path('/sys/devices/system/cpu/smt/control').read_text().strip()=='on'
    assert Path('/sys/bus/event_source/devices/cpu/perf_event_mux_interval_ms').read_text().strip()=='1'
    assert int(Path('/proc/sys/kernel/perf_event_paranoid').read_text())<=0
    assert {44,45,46,47}<=os.sched_getaffinity(0)
    assert all(Path('/sys/devices/system/cpu/cpu%s/cache/index3/id'%c).read_text().strip()=='11' for c in (44,45,46,47))
    assert 'cpuset' in Path('/sys/fs/cgroup/cgroup.subtree_control').read_text().split()
    assert shutil.disk_usage(BASE).free>2*1024**3
    for directory in ('runs','audits','analysis'):assert (BASE/directory).is_dir()
    assert not (BASE/'batch').exists(),'Formal attempt exists; no overwrite/retry'
    expected={
        BASE/'assets_application/xapian/xapian_integrated':'1bc955e5cb0268133fd2efabd73bb94a8a77e05e119048e549d81a9801d8ef8e',
        BASE/'assets_application/xapian/xapian-core-1.2.13/install/lib/libxapian.so.22':'fa71e3e757d725ba497d993980dce270c173c43a923fc33199b5b2f955e3d75f',
        BASE/'assets_freqmine/inst/amd64-linux.gcc/bin/freqmine':'de6f8ccd9837052a4268c0e961a3509a6c570007b17c7184186a4ac073a70824',
        BASE/'assets_freqmine/run/webdocs_250k.dat':'18f305d794e19b9e1052b1058beced50a673c61f85bf1b6b02ede8f7bc884bce'}
    assets={str(path.resolve()):digest for path,digest in expected.items()}
    for path,digest in assets.items():assert sha(Path(path))==digest,path
    assert read(BASE.parent/'input_integrity.json')['passed']
    executable_paths=set(assets)-{str((BASE/'assets_freqmine/run/webdocs_250k.dat').resolve()),
        str((BASE/'assets_application/xapian/xapian-core-1.2.13/install/lib/libxapian.so.22').resolve())}
    for process in Path('/proc').iterdir():
        if not process.name.isdigit():continue
        try:executable=os.readlink(process/'exe')
        except (OSError,FileNotFoundError):continue
        assert executable not in executable_paths,'A benchmark using these assets is already active'
    record=dict(passed=True,source_manifest_sha256=sha(BASE/'source_manifest.json'),assets=assets,
        formal_cases=9,common_LC_seconds=600,expected_requests_per_case=1002000,
        methods=['S','I','C'],paired_seeds=[6501,6502,6503],prior_realBE_audit_sha256=sha(parent/'real_BE_qualification.json'),
        offline_qualification_sha256=sha(BASE/'formal_offline_qualification.json'),SMT='on',multiplex_ms=1,
        formal_evaluation_started=False,workload_started=False)
    if args.build:
        assert not (BASE/'formal_readiness.json').exists()
        save(BASE/'formal_readiness.json',record)
    else:
        old=read(BASE/'formal_readiness.json');assert old['source_manifest_sha256']==record['source_manifest_sha256'] and old['assets']==assets
    print('FORMAL9 READY: sources, static/I/C checks, assets and server state passed; no workload started')


if __name__=='__main__':main()
