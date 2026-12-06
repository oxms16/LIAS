"""Synthetic API demonstration. No experimental performance or hardware I/O."""
import json
from lias import AuxiliaryConfig, LearningConfig, LiasConfig, LiasEngine


def main():
    config = LiasConfig('synthetic-demo', ('e',), ('i',), LearningConfig(.2),
                        auxiliary=AuxiliaryConfig(features=('a', 'b')))
    engine = LiasEngine(config)
    events = []
    for n in range(90):
        value = 1. if n < 45 else 3.
        result = engine.observe(dict(rates=dict(e=value, i=value, a=1., b=1., instructions=10.),
            valid=True, full_interval=True, begin_seconds=float(n), end_seconds=n+1.,
            observed_seconds=n+1.01), observer=True)
        if n in (19, 39, 45, 64, 89):
            events.append(dict(frame=n, reference=engine.signals.baseline,
                               iie=result['signals'].get('iie'),
                               ucl_ready=result['signals']['ucl_ready']))
    print(json.dumps(dict(role='synthetic_API_demo', hardware_executed=False,
                          config_sha256=config.fingerprint, selected_observations=events), indent=2))


if __name__ == '__main__':
    main()
