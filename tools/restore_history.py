"""Restore archived historical sources, checking every member before writing."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def restore(output):
    output = output.resolve()
    plan = json.loads((ROOT/'provenance/cleanup_20261206.json').read_text(encoding='utf-8'))
    expected = {item['path']: item for item in plan['archived_files']}
    payload = {}
    with tarfile.open(ROOT/plan['history_archive'], 'r:gz') as archive:
        for member in archive.getmembers():
            if not member.isfile() or member.name not in expected or member.name in payload:
                raise ValueError(f'Unexpected archive member: {member.name}')
            target = (output/member.name).resolve()
            if not target.is_relative_to(output):
                raise ValueError('Archive path escapes output directory')
            content = archive.extractfile(member).read()
            if hashlib.sha256(content).hexdigest() != expected[member.name]['sha256']:
                raise ValueError(f'Archive hash mismatch: {member.name}')
            if target.exists() and target.read_bytes() != content:
                raise FileExistsError(f'Refusing to overwrite changed file: {target}')
            payload[member.name] = (target, content)
    if set(payload) != set(expected):
        raise ValueError('Historical archive is incomplete')
    for target, content in payload.values():
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_bytes(content)
    return len(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps({'restored_files': restore(args.output), 'output': str(args.output.resolve())}))
