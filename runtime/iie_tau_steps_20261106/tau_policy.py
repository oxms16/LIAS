"""Frozen-baseline policies;causal tau smoothing and user-defined half-up steps."""
import copy
import math


def quantile(values, q=.95):
    values = sorted(values)
    if not values or not all(math.isfinite(v) for v in values):
        raise ValueError('Finite nonempty fitting sample required')
    at = (len(values)-1)*q
    low, high = math.floor(at), math.ceil(at)
    return values[low]+(values[high]-values[low])*(at-low)


def resource_step(strategy, value, tau, remaining):
    """No per-action cap;clamp only against remaining total CPU budget."""
    if remaining < 1:
        raise ValueError('No available CPU budget')
    ratio, reason, requested = None, 'not_applicable', 1
    if strategy == 'S4':
        if tau <= 0:
            reason = 'nonpositive_tau_plus1_fallback'
        else:
            ratio = value/tau
            if math.isfinite(ratio):
                requested = max(1, math.floor(ratio+.5))
                reason = 'positive_ratio_half_up'
            else:
                ratio, requested, reason = None, None, 'overflow_saturate_remaining_budget'
    applied = remaining if requested is None else min(requested, remaining)
    return {'ratio': ratio, 'ratio_status': reason, 'requested_cpu_step': requested,
            'remaining_budget': remaining, 'iie_cpu_step': applied}


class ActivePolicy:
    def __init__(self, strategy, features, tau0, transition=5., fit_frames=20,
                 consecutive=3, floor=1., gap_tolerance=.05, max_cores=6, beta=.5):
        if (strategy not in ['S0', 'S2', 'S3', 'S4'] or not features or len(set(features)) != len(features)
                or not math.isfinite(tau0) or transition < 0 or fit_frames < 2 or consecutive < 1
                or floor <= 0 or gap_tolerance < 0 or max_cores != 6 or beta != .5):
            raise ValueError('Invalid fourgroup parameters;beta0.5 and cap6 frozen for development')
        self.strategy, self.features, self.tau0 = strategy, list(features), tau0
        self.transition, self.n, self.k = transition, fit_frames, consecutive
        self.floor, self.tolerance, self.cap, self.beta = floor, gap_tolerance, max_cores, beta
        self.base0 = self.base = None
        self.tau, self.epoch, self.pending = tau0, None, None
        self.epochs, self.streak = [], 0
        self.last_id, self.last_end, self.next_ticket = -1, None, 1

    def value(self, rates, baseline):
        return sum((rates[n]-baseline[n])/max(baseline[n], self.floor) for n in self.features)/len(self.features)

    def publish(self, frame_id, observed, target, kind):
        old = self.tau
        self.tau = (1-self.beta)*old+self.beta*target if self.strategy == 'S3' else target
        update = {'frame_id': frame_id, 'observed_seconds': observed, 'before': old,
                  'candidate': target, 'after': self.tau, 'kind': kind}
        self.epoch['tau_updates'].append(update)
        return kind

    def observe(self, frame_id, begin, end, observed, rates, common, baseline, cores):
        if frame_id <= self.last_id or end <= begin or not 3 <= cores <= self.cap:
            raise ValueError('Duplicate/reversed frame or unexpected allocation')
        if self.pending is not None:
            raise RuntimeError('Verify a pending action before observing another frame')
        self.last_id = frame_id
        if baseline is not None:
            initial = {n: float(baseline[n]) for n in self.features}
            if self.base0 is None:
                self.base0, self.base = initial, dict(initial)
            elif initial != self.base0:
                raise ValueError('Initial baseline changed')
        good = (common.get('state') == 'observed' and rates is not None and self.base0 is not None
                and all(n in rates and math.isfinite(rates[n]) and rates[n] >= 0 for n in self.features))
        phase, ready, member, value, gap = 'initial', False, False, None, 0.
        threshold, update_kind = self.tau, None
        if not good:
            phase = 'invalid' if common.get('state') == 'invalid' else 'initial'
            self.streak, self.last_end = 0, None
        else:
            if self.last_end is not None:
                if end <= self.last_end or begin < self.last_end-self.tolerance:
                    raise ValueError('Overlapping/reversed observation')
                gap = max(0., begin-self.last_end)
                if gap > self.tolerance:
                    self.streak = 0
            self.last_end = end
            value = self.value(rates, self.base0)
            if not math.isclose(value, common['iie'], rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError('All four policies must use unchanged initial-baseline IIE')
            epoch = self.epoch
            if epoch is None:
                phase, ready = 'pre_action', bool(common['ucl_ready'])
            elif begin < epoch['verified_seconds']+self.transition:
                phase = 'transition'
            elif self.strategy == 'S0':
                phase, ready = 'active', True
            elif len(epoch['fit']) < self.n:
                phase, member = 'learning', True
                epoch['fit'].append({'frame_id': frame_id, 'begin_seconds': begin, 'end_seconds': end,
                                     'observed_seconds': observed, 'rates': {n: rates[n] for n in self.features}})
                if len(epoch['fit']) == self.n:
                    target = quantile([self.value(f['rates'], self.base0) for f in epoch['fit']])
                    epoch.update(candidate_tau=target, fit_end=end, fit_observed=observed,
                                 baseline_after=dict(self.base0))
                    update_kind = self.publish(frame_id, observed, target,
                                               'fit_initial_smooth' if self.strategy == 'S3' else 'fit_replace')
                    epoch['tau_after'] = self.tau
            else:
                if begin < epoch['fit_end']-1e-9 or observed < epoch['fit_observed']:
                    raise ValueError('Fit data reused for validation')
                phase, ready = 'active', True
        above = bool(ready and value > threshold)
        self.streak = min(self.k, self.streak+1) if above else 0
        alarm = bool(ready and self.streak >= self.k)
        ticket = None
        if alarm and cores < self.cap:
            step = resource_step(self.strategy, value, threshold, self.cap-cores)
            ticket = {'id': self.next_ticket, 'trigger_frame_id': frame_id, 'strategy': self.strategy,
                      'from_cores': cores, 'to_cores': cores+step['iie_cpu_step'], 'from_ways': 8, 'to_ways': 8,
                      'changes_resources': True, 'eie_branch': False, 'iie_branch': True, 'needs_rf': False,
                      'value': value, 'threshold': threshold, 'trigger_end_seconds': end, **step}
            self.next_ticket += 1
            self.pending = dict(ticket)
        elif good and ready and self.strategy == 'S3' and self.epoch is not None:
            # This publication is for the NEXT valid observation;the current decision used threshold.
            update_kind = self.publish(frame_id, observed, self.epoch['candidate_tau'], 'future_smooth')
        return {'strategy': self.strategy, 'phase': phase, 'ready': ready, 'fit_member': member,
                'epoch': len(self.epochs), 'value': value, 'threshold': threshold,
                'tau_after_observation': self.tau, 'tau_update_kind': update_kind,
                'candidate_tau': self.epoch['candidate_tau'] if self.epoch is not None else None,
                'above': above, 'streak': self.streak, 'alarm': alarm,
                'at_cap': cores == self.cap, 'gap_seconds': gap, 'ticket': ticket}

    def intervene(self, action):
        if (self.pending is None or any(action.get(k) != v for k, v in self.pending.items())
                or not action.get('verified') or not action['trigger_end_seconds'] <= action['start_seconds'] <= action['verified_seconds']):
            raise ValueError('Unrequested/mismatched/unverified intervention')
        if self.tau != action['threshold']:
            raise ValueError('Trigger tau must be frozen during physical actuation')
        epoch = {k: action[k] for k in ['id', 'trigger_frame_id', 'from_cores', 'to_cores', 'start_seconds', 'verified_seconds']}
        epoch.update(baseline_before=dict(self.base0), tau_before=self.tau, fit=[], candidate_tau=None,
                     fit_end=None, fit_observed=None, baseline_after=None, tau_after=None, tau_updates=[])
        self.epochs.append(epoch)
        self.epoch, self.pending, self.streak, self.last_end = epoch, None, 0, None

    def snapshot(self):
        return copy.deepcopy({'strategy': self.strategy, 'baseline0': self.base0,
                              'baseline': self.base, 'tau0': self.tau0, 'tau': self.tau,
                              'beta': self.beta, 'epochs': self.epochs, 'pending': self.pending})
