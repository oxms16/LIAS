"""Refuse long workflow unless source-matched real A/I paths passed."""
import argparse
import json
from pathlib import Path
from common import HERE,identities,sha,asset_check,command


def verify():
    data=json.loads((HERE/'readiness.json').read_text())
    if data['source_identities']!=identities():raise RuntimeError('Source changed after tested preflight')
    checked={}
    for mode,item in data['runs'].items():
        path=Path(item['summary_path'])
        if sha(path)!=item['summary_sha256']:raise RuntimeError('Preflight summary identity changed')
        r=json.loads(path.read_text())
        if r['status']!='passed' or not all(r['checks'].values()):raise RuntimeError('Preflight not passed')
        if mode=='A' and not(r['RF_calls']>=1 and any(a['eie_branch'] and a['RF'] is not None for a in r['actions'])):
            raise RuntimeError('No actual EIE-to-freshRF-to-action path')
        if mode=='I' and not(r['RF_calls']==0 and any(a['iie_branch'] for a in r['actions'])):
            raise RuntimeError('IIE-only path or RF-disabled guarantee missing')
        checked[mode]=str(path)
    if set(checked)!={'A','I'}:raise RuntimeError('Required real branch checks incomplete')
    asset_check()
    state=command(['docker','top','xapian','-eo','pid,comm'])
    if 'xapian_integrat' in state:raise RuntimeError('Xapian already active')
    return {'source_identities':data['source_identities'],'preflight':checked}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--manifest',type=Path);a=p.parse_args();data=verify()
    if a.manifest:
        if a.manifest.exists():raise FileExistsError('Refuse manifest overwrite')
        a.manifest.write_text(json.dumps(data,indent=2)+'\n')
    print('Sources and real A/I preflight match. Ready for6independent calibration +12actual A/B/C/I cases.',flush=True)
