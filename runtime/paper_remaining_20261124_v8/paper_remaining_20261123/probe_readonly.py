"""Read existing assets only. Does not start benchmarks or alter allocations."""
import hashlib
import json
import subprocess
from pathlib import Path


def command(args):
    value = subprocess.run(args, text=True, capture_output=True, timeout=30)
    return {'returncode': value.returncode, 'stdout': value.stdout, 'stderr': value.stderr}


if __name__ == '__main__':
    result = {'scope': 'read_only_asset_inventory', 'applications': {}}
    for name in ['xapian', 'moses', 'img-dnn', 'masstree', 'specjbb', 'login']:
        root = '/home/OSML_Artifact/apps/tailbench-v0.9/' + name
        inspected = command(['docker', 'inspect', name])
        info = json.loads(inspected['stdout'])[0] if inspected['returncode'] == 0 else None
        result['applications'][name] = {
            'image': info['Image'] if info else None,
            'resources': {k: info['HostConfig'][k] for k in ['CpusetCpus', 'CpusetMems', 'Memory', 'CpuQuota']} if info else None,
            'run_sh': command(['docker', 'exec', name, 'cat', root + '/run.sh']),
            'top': command(['docker', 'top', name, '-eo', 'pid,comm,args']),
        }
    for label, path in {
        'original_load_directory': '/data/yfqiao/lias_tpds_data/Fig05_11_load_pcs/data_load_pcs_final',
        'original_B_directory': '/data/yfqiao/lias_tpds_data/Fig10_eie/data_last_BE',
        'original_code_directory': '/data/yfqiao/exper/test_inter',
        'experiment_root': '/home/zhaoanbang/lias_revision',
    }.items():
        p = Path(path)
        result[label] = sorted(x.name for x in p.iterdir()) if p.exists() else None
    print(json.dumps(result))
