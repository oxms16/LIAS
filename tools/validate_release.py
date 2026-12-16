"""Read-only package identity/syntax checks. Never imports acquisition scripts."""
import hashlib,json,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def main():
    expected=json.loads((ROOT/'provenance/release_manifest.json').read_text(encoding='utf-8'))
    errors=[]
    for r in expected['files']:
        p=ROOT/r['path']
        if not p.is_file():errors.append({'path':r['path'],'error':'missing'});continue
        if hashlib.sha256(p.read_bytes()).hexdigest()!=r['sha256']:errors.append({'path':r['path'],'error':'hash mismatch'})
    python_files=[p for p in ROOT.rglob('*.py') if 'reproduced' not in p.relative_to(ROOT).parts]
    for p in python_files:
        if '.venv' in p.parts:continue
        try:compile(p.read_text(encoding='utf-8-sig'),str(p),'exec')
        except Exception as e:errors.append({'path':str(p.relative_to(ROOT)),'error':str(e)})
    # Archived run notes keep the original bytes for experiment provenance.
    original_language = set(expected.get('original_language_files', ()))
    hashed_paths = {entry['path'] for entry in expected['files']}
    for path in sorted(original_language - hashed_paths):
        errors.append({'path': path, 'error': 'Original-language file is missing from the hash manifest'})
    english_files = 0
    for p in ROOT.rglob('*'):
        if not p.is_file() or p.suffix not in ('.py', '.sh', '.c', '.cpp', '.md', '.ipynb'):
            continue
        if '.git' in p.parts or '.venv' in p.parts or '__pycache__' in p.parts or 'reproduced' in p.relative_to(ROOT).parts:
            continue
        if p.relative_to(ROOT).as_posix() in original_language:
            continue
        english_files += 1
        if re.search(r'[\u3400-\u9fff]', p.read_text(encoding='utf-8-sig')):
            errors.append({'path':str(p.relative_to(ROOT)), 'error':'Non-English source/documentation text'})
    result={'files_checked':len(expected['files']),'python_files_parsed':len(python_files),
            'english_source_files_checked':english_files,
            'errors':errors,'hardware_executed':False,
            'scope':'Identity and syntax only. See docs/KNOWN_GAPS.md for deployment and data limits.'}
    print(json.dumps(result,indent=2))
    if errors:raise SystemExit(1)

if __name__=='__main__':main()
