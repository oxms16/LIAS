"""Create a reviewable source bundle, excluding experiments/results and native data."""
import json
import zipfile
from common import HERE, save, sha, verify_vendor
from run import source_identity


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', type=int, required=True, help='New, unused source archive version')
    args = parser.parse_args()
    target = HERE.parent / f'paper_remaining_20261123_source_v{args.version}.zip'
    if target.exists():
        parser.error('Source archive already exists; use a new version instead of overwriting it')
    verify_vendor()
    identity = source_identity()
    names = set(identity) | {'README.md', 'feature_sources.json', 'login_selection_matrix.json',
                             'selection_input_provenance.json', 'existing_calibration_registry.json', 'planned_matrix.json',
                             'local_check_report.json', 'duration_estimate.json', 'offline_preparation_20261123.json',
                             'offline_validation_20261123.json', 'pending_profile_matrix.json'}
    manifest = {'status': 'CODE_DESIGN_LOCALLY_TESTED_NOT_HARDWARE_QUALIFIED',
                'source_identity': identity, 'files': {name: sha(HERE / name) for name in sorted(names)},
                'known_missing_input': 'Login independent selection/training and matching calibration; pipeline and collection plan implemented', 'hardware_started': False}
    manifest_name = f'source_manifest_v{args.version}.json'
    save(HERE / manifest_name, manifest)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(names | {manifest_name}):
            archive.write(HERE / name, arcname='paper_remaining_20261123/' + name)
    with zipfile.ZipFile(target) as archive:
        assert archive.testzip() is None
        import hashlib
        for name, digest in manifest['files'].items():
            assert hashlib.sha256(archive.read('paper_remaining_20261123/' + name)).hexdigest() == digest
    save(HERE / f'bundle_identity_v{args.version}.json', {'archive': str(target), 'sha256': sha(target), 'files': len(names) + 1})
    print(json.dumps({'archive': target.name, 'files': len(names) + 1, 'verified': True}))
