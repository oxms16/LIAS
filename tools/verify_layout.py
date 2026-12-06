"""Check reduced-layout preservation, source archive and standalone delivery."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def canonical(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=True).encode()).hexdigest()


def main():
    plan = json.loads((ROOT/'provenance/cleanup_20261206.json').read_text(encoding='utf-8'))
    with gzip.open(ROOT/plan['compressed_evidence']['retained_path'], 'rt', encoding='utf-8') as source:
        data = json.load(source)
    assert canonical(data) == plan['compressed_evidence']['canonical_json_sha256']
    assert len(data['runs']) == 60
    expected = {item['path']: item for item in plan['archived_files']}
    with tarfile.open(ROOT/plan['history_archive'], 'r:gz') as archive:
        members = archive.getmembers()
        assert len(members) == len(expected)
        assert {member.name for member in members} == set(expected)
        for member in members:
            assert member.isfile()
            content = archive.extractfile(member).read()
            assert hashlib.sha256(content).hexdigest() == expected[member.name]['sha256']
            if member.name.endswith('.py'):
                compile(content.decode('utf-8-sig'), member.name, 'exec')
    with zipfile.ZipFile(ROOT/'standalone/lias-0.1.0.zip') as archive:
        prefix = 'lias-0.1.0/'
        manifest = json.loads(archive.read(prefix+'provenance/manifest.json'))
        expected_names = {prefix+item['path'] for item in manifest['files']}
        assert set(archive.namelist()) == expected_names | {prefix+'provenance/manifest.json'}
        for item in manifest['files']:
            content = archive.read(prefix+item['path'])
            assert len(content) == item['bytes']
            assert hashlib.sha256(content).hexdigest() == item['sha256']
        core = list((ROOT/'src/lias').glob('*.py'))
        for path in core:
            assert archive.read(prefix+'lias/'+path.name) == path.read_bytes(), path.name
    inventory = json.loads((ROOT/'provenance/repository_inventory.json').read_text(encoding='utf-8'))
    # Git is optional when using a downloaded source archive.
    if (ROOT/'.git').exists():
        tracked = set(subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().strip('\0').split('\0'))
        listed = [item['path'] for item in inventory['files']]
        assert len(listed) == len(set(listed))
        assert set(listed) == tracked, 'Inventory differs from tracked branch contents'
    print(json.dumps({'historical_sources_verified': len(expected), 'BC_runs_preserved': len(data['runs']),
                      'standalone_core_files': len(core), 'standalone_payload_files': len(manifest['files'])+1,
                      'inventory_files': len(inventory['files']), 'hardware_executed': False}))


if __name__ == '__main__':
    main()
