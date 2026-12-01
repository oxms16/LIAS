"""Read-only final resource/file/original-source verification."""
import argparse
import json
from pathlib import Path
from run_response import load_base, save, sha


def verify(root):
    base=load_base(); manifest=json.loads((root/'manifest.json').read_text())
    files={n:base.command(['docker','exec','xapian','sha256sum',base.APP+'/'+n]).split()[0]==sha(root/'original_app_files'/n) for n in base.FILES}
    originals={'/data/yfqiao/lias_tpds/Fig13-15_schedule/run/run_pipeline.py':
               sha('/data/yfqiao/lias_tpds/Fig13-15_schedule/run/run_pipeline.py')=='8180b76f3d4fc6701cda495d6a0380c7ea4fd41db830252e9fdcb92c6db429c9'}
    for name,wanted in [('run.sh','e01b0d129b8c39f2b2876b5c3b9fbe5f43922eee48842bc2059fc1a778dd48fd'),
                        ('xapian_integrated','1bc955e5cb0268133fd2efabd73bb94a8a77e05e119048e549d81a9801d8ef8e')]:
        originals[name]=base.command(['docker','exec','xapian','sha256sum',base.APP+'/'+name]).split()[0]==wanted
    active_perf=[]
    for pidfile in root.glob('*/perf.pid'):
        pid=int(pidfile.read_text().strip()); path=Path(f'/proc/{pid}')
        if path.exists() and path.joinpath('comm').read_text().strip()=='perf' and str(pidfile.parent/'events.txt') in path.joinpath('cmdline').read_text():
            active_perf.append(pid)
    value={'snapshot_matches':base.snapshot('xapian')==manifest['original_snapshot'],
           'cat_matches':base.command(['sudo','-n','pqos','--iface=os','-s'])==(root/'cat_original.txt').read_text(),
           'files_restored':files,'original_sources_unchanged':originals,'app_pids':base.app_pids('xapian'),
           'owned_perf_pids':active_perf,
           'pressure_containers':base.command(['docker','ps','-aq','--filter','label=lias.source_response']).strip(),
           'numa0':base.command(['docker','inspect','--format','{{.HostConfig.CpusetMems}}','xapian']).strip()=='0'}
    value['passed']=value['snapshot_matches'] and value['cat_matches'] and value['numa0'] and all(files.values()) and all(originals.values()) and not value['app_pids'] and not active_perf and not value['pressure_containers']
    save(root/'restoration_audit.json',value);print(json.dumps(value),flush=True)
    if not value['passed']: raise RuntimeError('Final restoration/source check failed')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('root',type=Path);verify(parser.parse_args().root)
