"""Independent, fixed-allocation observers; no RF or actuator calls."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'vendor'))
from lias import LiasConfig, LiasEngine


class Observers:
    def __init__(self, configs):
        self.engines = {name: LiasEngine(LiasConfig.from_dict(config))
                        for name, config in configs.items()}
        self.previous_iie = dict.fromkeys(configs, False)

    def observe(self, name, frame):
        result = self.engines[name].observe(frame, observer=True)
        policy = result['iie_policy']
        alarm = bool(policy['alarm'])
        result['iie_new_alarm'] = alarm and not self.previous_iie[name]
        self.previous_iie[name] = alarm
        if result['ticket'] is not None or self.engines[name].learning:
            raise RuntimeError('Observer unexpectedly requested control or learning')
        return dict(application=name, **result)
