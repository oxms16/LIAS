"""EIE from the common moving reference, with the established auxiliary A."""

import sys

from design import ROOT

sys.path.insert(0, str(ROOT / 'eie_screen_20261106'))
from screen import Candidate


class Bank:
    def __init__(self, parameters, tau):
        self.tau = tau
        self.members = {
            'stall2_per_instruction': Candidate(
                parameters['source_spec']['candidate_features'], 'instructions'
            )
        }
        self.last = None
        self.streak = 0
        self.previous = False

    def observe(self, frame, common):
        original = {
            'state': common['state'], 'ready': common['ucl_ready'],
            'raw': common.get('raw_eie'), 'value': common.get('eie'),
            'ucl': common.get('ucl'), 'above': common.get('eie_above', False),
            'alarm': common.get('eie_alarm', False),
            'new_alarm': common.get('eie_new_alarm', False),
            'streak': common.get('eie_streak', 0),
            'terms': common.get('eie_terms', {}),
        }
        observation = {
            'rates': frame['rates'], 'valid': frame['valid'],
            'begin': frame['begin_seconds'], 'end': frame['end_seconds'],
        }
        auxiliary = self.members['stall2_per_instruction'].update(observation)
        return {'original10': original, 'stall2_per_instruction': auxiliary}, {}

    def snapshot(self):
        return {
            name: {
                'baseline': detector.base,
                'instruction_anchor': float(detector.anchor) if detector.anchor is not None else None,
                'features': detector.features, 'denominator': detector.denominator,
            }
            for name, detector in self.members.items()
        }
