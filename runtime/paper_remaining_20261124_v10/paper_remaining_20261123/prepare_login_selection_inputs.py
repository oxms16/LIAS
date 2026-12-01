"""Declare the reusable Login candidate pool and independent collection plan."""
from common import HERE, read, save
from login_selection import DEFAULTS, collector_plan


if __name__ == '__main__':
    apps = read(HERE / 'applications.json')
    events = list(dict.fromkeys(event for name, app in apps.items() if name != 'login'
                               for event in (app['iie_features'] or [])))
    (HERE / 'login_candidate_events.txt').write_text(
        '# Candidate pool: union of existing five-LC IIE PCs; not final Login features.\n' + '\n'.join(events) + '\n')
    save(HERE / 'selection_config.json', DEFAULTS)
    save(HERE / 'login_selection_matrix.json', collector_plan(events))
    save(HERE / 'selection_input_provenance.json', {
        'user_decision': 'Rebuild Login IIE PCs using the original PC-selection workflow',
        'candidate_pool': 'Existing five-LC IIE PC union; explicit reusable pool, not a claim of full-platform optimality',
        'candidate_count': len(events), 'window_and_rank_settings': 'Explicit operational defaults; original paper does not specify their numeric values',
        'method': 'MI regression to latency; RF importance on window QoS labels; rank intersection; d=1-abs(corr) agglomerative clusters; max-importance representative',
        'training_seeds': [6801, 6803], 'evaluation_seeds': [6501, 6503, 6505],
        'hardware_started': False, 'PCs_selected': False,
        'PMU_gate': 'Listed existence is not qualification. All candidates must pass actual runtime/coverage; never zero-fill or synthesize cross-run vectors.'})
    print({'candidate_events': len(events), 'collection_runs': 2, 'PCs_selected': False})
