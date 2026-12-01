"""Register verified prior independent profiles, without relabeling evaluation runs."""
import argparse
from pathlib import Path
from common import HERE, read, save, sha, feature_identity


def register(replay_path, workspace):
    data = read(replay_path)
    if data['settings']['IIE'] != 'absolute, unsmoothed' or data['settings']['qos_ms'] != 10:
        raise ValueError('Prior replay formula/QoS differs')
    apps = read(HERE / 'applications.json')
    profiles, evidence = {}, []
    for name, result in data['calibration_details'].items():
        app = apps[name]
        if (app['cores'], app['ways'], app['qos_ms']) != (3, 8, 10):
            continue
        for path, expected in result['sources'].items():
            if sha(workspace / path) != expected:
                raise ValueError('Prior raw calibration identity changed: ' + path)
        safe = [int(q) for q, trials in result['groups'].items()
                if len(trials) == 2 and all(trial['safe'] for trial in trials)]
        assert result['qps'] == max(safe)
        if result['tau'] != app['initial_tau']:
            raise ValueError('Frozen system tau does not match the independently recomputed calibration')
        profile_path = next(workspace / path for path in result['sources'] if path.endswith('/protocol.json'))
        protocol = read(profile_path)
        p = protocol.get('parameters', protocol)
        assert p['eie_features'] == app['eie_features'] and p['iie_features'] == app['iie_features']
        profiles[name] = {'qualified': True, 'selected_qps': result['qps'], 'safe_qps': sorted(safe),
            'tau': result['tau'], 'sample_count': result['sample_count'], 'feature_identity': feature_identity(app),
            'reference_qps': app['system_low_qps'],
            'role': 'Reused independent fixed-resource source; not new measurements',
            'C_scope': 'Only reusable for evaluation with matching initial reference QPS; percentage plots may need another profile'}
        evidence.append({'application': name, 'source_hashes_verified': len(result['sources']), 'protocol': str(profile_path)})
    return {'profiles': profiles, 'evidence': evidence, 'replay_sha256': sha(replay_path), 'evaluation_used': False, 'hardware_started': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay', type=Path, required=True)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = register(args.replay, args.workspace)
    save(args.out, result)
    print({'registered_applications': sorted(result['profiles']), 'hardware_started': False})
