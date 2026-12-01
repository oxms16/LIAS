"""Refuse manual batch launch if tested sources or preflight readiness changed."""
import hashlib
import json
from pathlib import Path
from run_response import identities

root=Path(__file__).resolve().parent
manifest=json.loads((root/'source_manifest.json').read_text())
for name,expected in manifest['files'].items():
    if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected:
        raise RuntimeError('Source changed: '+name)
ready=json.loads((root/'readiness.json').read_text())
if not ready['passed'] or ready['source_identities']!=identities():
    raise RuntimeError('Short checks do not match this collection implementation')
print('Source hashes and tested fix match. Ready to carry5valid cases and collect19remaining cases; frozen tau reused.')
