"""Live EIE/IIE with counter-only moving-reference admission."""

from ._moving import EIE, MovingReference, admit_reference, average, relative_deviations


class Signals:
    def __init__(self, eie_features, iie_features, baseline_frames, window, alpha, scale, _floor=None, *, confirmation=3, gap_tolerance=.05):
        self.gap_tolerance = gap_tolerance
        self.eie = list(eie_features)
        self.iie = list(iie_features)
        self.features = list(dict.fromkeys(self.eie + self.iie))
        self.reference = MovingReference(self.features, baseline_frames)
        self.detector = EIE(window, alpha, scale, confirmation, absolute=True, ucl_source='smoothed')
        self.baseline = None
        self.last_end = None
        self.last_action_end = None

    def update(self, frame):
        rates = frame['rates'] if frame['valid'] else None
        if not self.reference.valid(rates) or not admit_reference(frame, self.last_action_end):
            self.last_end = None
            self.detector.update({}, adjacent=False)
            return {'state': 'invalid', 'ucl_ready': False, 'iie': None}
        means = self.reference.means()
        adjacent = self.last_end is not None and abs(frame['begin_seconds'] - self.last_end) <= self.gap_tolerance
        self.last_end = frame['end_seconds']
        if means is None:
            if admit_reference(frame, self.last_action_end):
                self.reference.admit(rates)
            self.baseline = self.reference.means()
            return {'state': 'fitting', 'ucl_ready': False, 'iie': None}
        eie_terms = relative_deviations(rates, means, self.eie)
        iie_terms = relative_deviations(rates, means, self.iie)
        eie = self.detector.update(eie_terms, adjacent=adjacent)
        iie = average(iie_terms, absolute=True)
        admitted = admit_reference(frame, self.last_action_end)
        if admitted:
            self.reference.admit(rates)
        self.baseline = self.reference.means()
        return {'state': 'observed' if iie is not None else 'invalid',
                'reference': means, 'reference_admitted': admitted,
                'eie_terms': eie_terms, 'iie_terms': iie_terms,
                'raw_eie': eie['raw'], 'eie': eie['value'], 'ucl': eie['ucl'],
                'ucl_ready': eie['ucl'] is not None, 'iie': iie,
                'eie_alarm': eie['alarm'], 'eie_new_alarm': eie['new_alarm'],
                'eie_streak': self.detector.streak, 'eie_above': eie['above']}

    def intervened(self, verified_seconds):
        self.last_action_end = verified_seconds
        self.last_end = None
        self.detector.streak = 0

    def half_second_iie(self, frame):
        means = self.reference.means()
        rates = frame['rates'] if frame['valid'] else None
        if means is None or not self.reference.valid(rates) or not admit_reference(frame, self.last_action_end):
            return {'state': 'invalid', 'iie': None, 'ucl_ready': False}
        terms = relative_deviations(rates, means, self.iie)
        value = average(terms, absolute=True)
        return {'state': 'observed' if value is not None else 'invalid',
                'iie': value, 'ucl_ready': self.detector.window.maxlen == len(self.detector.window),
                'iie_terms': terms, 'reference': means}
