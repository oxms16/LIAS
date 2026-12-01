"""Counter-only common controller; RF is requested before an EIE action plan."""
import random
from collections import Counter, deque


class Controller:
    def __init__(self, mode, tau, protocol, fallback_seed=42):
        if mode not in ['A', 'B', 'C', 'I'] or mode in ['C', 'I'] and tau is None:
            raise ValueError('Unknown mode or missing IIE threshold')
        self.mode, self.tau, self.p = mode, tau, protocol
        self.eie_streak = self.iie_streak = 0
        self.previous_eie = None
        self.rf_history = deque(maxlen=5)
        self.rng = random.Random(fallback_seed)
        self.sequence = 0
        self.resolved = set()

    def gap(self):
        self.eie_streak = self.iie_streak = 0

    def observe(self, obs, cores, ways):
        if obs['state'] != 'observed':
            self.gap()
            return None
        threshold = self.p['fixed_T'] if self.mode == 'A' else obs['ucl']
        ready = obs['ucl_ready']
        self.eie_streak = self.eie_streak+1 if ready and obs['eie'] > threshold else 0
        self.iie_streak = self.iie_streak+1 if ready and self.tau is not None and obs['iie'] > self.tau else 0
        self.sequence += 1
        eie = self.mode != 'I' and self.eie_streak >= self.p['consecutive']
        iie = self.mode in ['C', 'I'] and self.iie_streak >= self.p['consecutive']
        growth = ((obs['eie']-self.previous_eie)/self.previous_eie
                  if self.previous_eie is not None and self.previous_eie > 0 else 0.)
        self.previous_eie = obs['eie']
        return {'id': self.sequence, 'mode': self.mode, 'eie_branch': eie, 'iie_branch': iie,
                'needs_rf': eie and (cores < self.p['max_cores'] or ways < self.p['max_ways']),
                'eie_streak': self.eie_streak, 'iie_streak': self.iie_streak,
                'threshold': threshold, 'eie': obs['eie'], 'iie': obs['iie'],
                'growth': growth, 'from_cores': cores, 'from_ways': ways}

    def resolve(self, ticket, rf=None):
        if ticket['id'] != self.sequence or ticket['id'] in self.resolved:
            raise RuntimeError('Stale or duplicate controller ticket')
        if ticket['needs_rf'] and rf not in [0, 1, 2, 3]:
            raise RuntimeError('EIE action requires a fresh validated RF prediction')
        if not ticket['needs_rf'] and rf is not None:
            raise RuntimeError('Unexpected RF input for a disabled/capped EIE branch')
        self.resolved.add(ticket['id'])
        out = {**ticket, 'rf': rf}
        cpu = 2 if ticket['iie_branch'] else 0
        cache = 0
        if ticket['needs_rf']:
            self.rf_history.append(rf)
            resolved = rf or Counter(self.rf_history).most_common(1)[0][0]
            if resolved == 0:
                resolved = self.rng.choice([1, 2])
                out['seeded_rf0_fallback'] = resolved
            out['resolved_rf'] = resolved
            if resolved == 1:
                cpu = max(cpu, 1 if ticket['growth'] < 1 else 2)
            else:
                cache = 2 if ticket['growth'] < 1 else 4
        out['to_cores'] = min(self.p['max_cores'], ticket['from_cores']+cpu)
        out['to_ways'] = min(self.p['max_ways'], ticket['from_ways']+cache)
        out['changes_resources'] = out['to_cores'] != ticket['from_cores'] or out['to_ways'] != ticket['from_ways']
        if ticket['eie_branch'] or ticket['iie_branch']:
            self.gap()
        return out
