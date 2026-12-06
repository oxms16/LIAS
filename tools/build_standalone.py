"""Build a relocatable LIAS source distribution from the canonical package.

Run from any directory. Requires NumPy only for frozen-model reference fixtures.
Never copies experiments, Git history, environments, or unpublished data.
"""
import argparse
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def build(destination):
    destination = destination.resolve()
    if destination == ROOT:
        raise ValueError('Output must not overwrite the source repository root')
    destination.mkdir(parents=True, exist_ok=True)
    for source in sorted((ROOT/'src/lias').glob('*.py')):
        target = destination/'lias'/source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    write(destination/'pyproject.toml', '''[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "lias"
version = "0.1.0"
description = "Standalone counter-only LIAS monitoring and joint resource decisions"
readme = "README.md"
requires-python = ">=3.11"
dependencies = ["numpy>=1.24,<3"]

[project.scripts]
lias = "lias.cli:main"

[tool.setuptools.packages.find]
where = ["."]
include = ["lias", "lias.*"]
''')
    write(destination/'requirements.txt', 'numpy>=1.24,<3\n')
    write(destination/'MANIFEST.in', '''include README.md LIAS_PACKAGE.md NOTICE.md requirements.txt
recursive-include docs *.md
recursive-include examples *.py *.json
recursive-include models *.npz *.json
recursive-include tests *.py *.json
recursive-include provenance *.json
''')
    write(destination/'.gitignore', '__pycache__/\n*.pyc\n*.egg-info/\n.venv/\nbuild/\ndist/\n')
    for name in ('README.md', 'NOTICE.md', 'BACKEND.md', 'run_service.py'):
        source = ROOT/'tools/standalone_templates'/name
        target = destination/({'BACKEND.md': 'docs/BACKEND.md',
                               'run_service.py': 'examples/run_service.py'}.get(name, name))
        write(target, source.read_text(encoding='utf-8'))
    guide = (ROOT/'docs/LIAS_PACKAGE.md').read_text(encoding='utf-8').replace('src/lias/', 'lias/')
    guide = guide.replace('# Unified LIAS package', '# Unified LIAS package\n\n'
        'Standalone edition: model assets live in `models/`. References below to\n'
        '`runtime/`, original-source migration tests and measured replays describe\n'
        'the full research repository, not dependencies of this folder. Portable\n'
        'tests here cover engine/interfaces, frozen predictions and bundle integrity.\n'
        'See README.md for standalone installation and verification.\n')
    write(destination/'LIAS_PACKAGE.md', guide)
    write(destination/'examples/run_observer.py', (ROOT/'examples/run_observer.py').read_text(encoding='utf-8'))
    origins = json.loads((ROOT/'examples/config_origins.json').read_text(encoding='utf-8'))
    for app in ('xapian', 'moses', 'img-dnn'):
        modeldir = ROOT/'runtime/moving_ref_rf_bic_20261123/models'/app
        for name in ('rf_arrays.npz', 'model_identity.json'):
            target = destination/'models'/app/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(modeldir/name, target)
        config = json.loads((ROOT/'examples/configs'/f'{app}.json').read_text(encoding='utf-8'))
        config['model_path'] = f'../../models/{app}/rf_arrays.npz'
        write(destination/'examples/configs'/f'{app}.json', json.dumps(config, indent=2)+'\n')
        origins['applications'][app]['model_identity'] = f'models/{app}/model_identity.json'
    write(destination/'examples/config_origins.json', json.dumps(origins, indent=2)+'\n')

    # Keep migration comparisons in the full repository. Portable tests retain
    # all remaining checks, replacing only the historical RF comparison with
    # frozen outputs from that same historical inference implementation.
    source = (ROOT/'tests/test_lias.py').read_text(encoding='utf-8')
    lines = source.splitlines(keepends=True)
    removals = []
    for node in ast.walk(ast.parse(source)):
        if ((isinstance(node, ast.ClassDef) and node.name == 'MigrationParityTests') or
            (isinstance(node, ast.FunctionDef) and node.name in ('load', 'test_frozen_forests_match_existing_arrays'))):
            removals.append((node.lineno-1, node.end_lineno))
    for start, end in sorted(removals, reverse=True):
        del lines[start:end]
    source = ''.join(lines).replace('"""Core migration parity and integration contract tests; never use hardware."""',
        '"""Portable configuration, engine and integration tests; no historical files."""')
    write(destination/'tests/test_lias.py', source)

    import numpy as np
    spec = importlib.util.spec_from_file_location('reference_rf', ROOT/'runtime/moving_ref_rf_bic_20261123/rf_inference.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    vectors = np.random.default_rng(42).integers(0, 10000000, size=(100, 10))
    fixture = {'role': 'Synthetic regression vectors; not classifier accuracy evidence',
               'reference': 'runtime/moving_ref_rf_bic_20261123/rf_inference.py',
               'reference_sha256': hashlib.sha256(Path(spec.origin).read_bytes()).hexdigest(),
               'counts': vectors.tolist(), 'applications': {}}
    for app in ('xapian', 'moses', 'img-dnn'):
        labels, probabilities, _ = module.FrozenRF(destination/'models'/app/'rf_arrays.npz').infer(vectors)
        fixture['applications'][app] = {'labels': labels.tolist(), 'probabilities': probabilities.tolist()}
    write(destination/'tests/fixtures/rf_predictions.json', json.dumps(fixture, indent=2)+'\n')
    write(destination/'tests/test_distribution.py', (ROOT/'tools/standalone_templates/test_distribution.py').read_text(encoding='utf-8'))
    history = json.loads((ROOT/'provenance/unified_package_sources.json').read_text(encoding='utf-8'))
    history['distribution'] = 'Standalone source bundle; core files copied byte-for-byte from src/lias'
    history['license_status'] = 'Project license not selected; see NOTICE.md'
    write(destination/'provenance/algorithm_sources.json', json.dumps(history, indent=2)+'\n')
    # Only inventory the explicit standalone payload, even when building into
    # the user's outer directory, which also contains an unrelated repository.
    allowed = {'lias', 'models', 'examples', 'tests', 'docs', 'provenance'}
    root_files = {'pyproject.toml', 'requirements.txt', 'MANIFEST.in', '.gitignore',
                  'README.md', 'NOTICE.md', 'LIAS_PACKAGE.md'}
    paths = sorted([destination/name for name in root_files] + [
        p for name in allowed for p in (destination/name).rglob('*') if p.is_file()
        and '__pycache__' not in p.parts and p.name != 'manifest.json'])
    manifest = {'version': '0.1.0', 'hardware_executed': False, 'files': [
        {'path': p.relative_to(destination).as_posix(), 'bytes': p.stat().st_size,
         'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]}
    write(destination/'provenance/manifest.json', json.dumps(manifest, indent=2)+'\n')
    return paths + [destination/'provenance/manifest.json']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'standalone/lias')
    parser.add_argument('--archive', type=Path, help='Optional complete source ZIP')
    args = parser.parse_args()
    paths = build(args.output)
    if args.archive:
        args.archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(args.archive, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path in paths:
                archive.write(path, 'lias-0.1.0/'+path.relative_to(args.output.resolve()).as_posix())
    print(json.dumps({'output': str(args.output.resolve()), 'files': len(paths),
                      'archive': str(args.archive) if args.archive else None}))


if __name__ == '__main__':
    main()
