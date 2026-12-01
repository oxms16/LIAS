"""Nominal design time, not a promise of observed completion time."""
import json
from collections import defaultdict
from common import HERE, save
from design import cases
from run import technical_subset, plan


if __name__ == '__main__':
    formal = cases()
    by_stage = defaultdict(lambda: {'runs': 0, 'nominal_seconds_including_warmup': 0})
    for case in formal:
        by_stage[case['stage']]['runs'] += 1
        by_stage[case['stage']]['nominal_seconds_including_warmup'] += case['end_seconds'] + case['warmup_seconds']
    technical = technical_subset(plan(['B', 'C', 'E', 'F'], None, {}))
    result = {'formal': dict(by_stage), 'formal_hours': sum(c['end_seconds'] + 15 for c in formal) / 3600,
              'technical_components': len(technical), 'technical_nominal_hours': sum(r['case']['end_seconds'] + 15 for r in technical) / 3600,
              'engineering_planning_hours': [14, 20],
              'supervision_poll_seconds': 3600, 'alternative_supervision_poll_seconds': 1800,
              'approximate_regular_inspections_in_20_hours': 20,
              'excluded_from_nominal': ['Login_selection', 'missing_profiles', 'asset_setup', 'queue_drain', 'BE_drain', 'audits', 'failures_and_repairs'],
              'execution_authorized_now': False, 'start_condition': 'User explicitly reports current experiment ended and authorizes start'}
    save(HERE / 'duration_estimate.json', result)
    print(json.dumps(result))
