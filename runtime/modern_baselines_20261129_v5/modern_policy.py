"""Two modern policy plugins consuming explicit, externally acquired telemetry."""


class ModernPolicy:
    def __init__(self,method,seed,mb_per_way=None):
        self.method=method
        if method=='OSML+':
            from osml_plus_adapter import OSMLPlus
            self.policy=OSMLPlus(seed=seed,mb_per_way=mb_per_way)
        elif method=='Orchid':
            from orchid_adapter import Orchid
            self.policy=Orchid(seed=seed)
        else:raise ValueError('Modern baseline method must be OSML+ or Orchid')

    def observe(self,data):
        # A P99-only call cannot represent these author policies.
        if self.method=='OSML+':
            return self.policy.observe(features=data['osml_features'],p99_ms=data['p99_ms'],
                cores=data['cores'],ways=data['ways'],sample_id=data['sample_id'],provenance=data['provenance'],latency_report_id=data.get('report_id'))
        from orchid_adapter import observation
        keys=('ipc','isolated_ipc','contexts','fair_reward','th_reward','reward_definition','context_definition','sample_id')
        obs=observation(**{key:data[key] for key in keys})
        result=self.policy.observe((data['cores'],data['ways'],100),obs)
        return dict(method='Orchid',target_cores=result['next_action']['cores'],
                    target_ways=result['next_action']['ways'],record=result,hardware_verified=False)
