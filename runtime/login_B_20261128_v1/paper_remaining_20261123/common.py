"""Portable file helpers; no hardware side effects on import."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'vendor'))


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.writing')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            value.update(chunk)
    return value.hexdigest()


def command(args, timeout=30):
    return subprocess.run(list(map(str, args)), check=True, capture_output=True,
                          text=True, timeout=timeout).stdout


def inspect(name):
    return json.loads(command(['docker', 'inspect', name]))[0]


def partition(cores, ways, shared=False):
    if type(cores) is not int or type(ways) is not int or not 0 < cores < 10 or not 0 < ways < 20:
        raise ValueError('Allocation must leave both workloads a nonempty share')
    mask = ((1 << ways) - 1) << (20 - ways)
    return {'lc_cpus': ','.join(map(str, range(cores))), 'be_cpus': ','.join(map(str, range(cores, 10))),
            'lc_mask': hex(mask), 'be_mask': hex((1 << 20) - 1 if shared else ((1 << 20) - 1) ^ mask)}


def feature_identity(app):
    return hashlib.sha256(json.dumps({k: app[k] for k in
        ['eie_features', 'iie_features', 'cores', 'ways', 'qos_ms']}, sort_keys=True).encode()).hexdigest()


def verify_vendor():
    sources = read(HERE / 'vendor_identity.json')
    for name, identity in sources.items():
        if sha(HERE / name) != identity['sha256']:
            raise ValueError('Frozen dependency or model changed: ' + name)
    return len(sources)
