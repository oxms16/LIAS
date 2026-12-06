"""Synthetic I-only backend: verified actions and post-action learning, no I/O."""
import json

from lias import Allocation, AuxiliaryConfig, LearningConfig, LiasConfig
from lias.service import LiasService


class SimulatedBackend:
    def __init__(self):
        self.clock = 0.0
        self.samples = 0
        self.allocation = Allocation(3, 8)

    def collect_detection(self, features, interval_seconds):
        begin = self.clock
        value = 1.0 if self.samples < 40 else 4.0
        rates = dict(e=1.0, i=value, a=1.0, b=1.0, instructions=10.0)
        self.clock = begin + interval_seconds + .01
        self.samples += 1
        return dict(rates={name: rates[name] for name in features}, valid=True,
                    full_interval=True, begin_seconds=begin,
                    end_seconds=begin+interval_seconds, observed_seconds=self.clock)

    def collect_classification(self, features, interval_seconds):
        raise RuntimeError('This I-only example never requests RF classification')

    def read_allocation(self):
        return self.allocation

    def apply(self, target):
        # A hardware implementation must enforce budgets and actual partitions.
        self.allocation = target

    def monotonic(self):
        return self.clock


def run_demo():
    config = LiasConfig('synthetic-service', ('e',), ('i',), LearningConfig(.2),
                        mode='I', auxiliary=AuxiliaryConfig(features=('a', 'b')))
    backend = SimulatedBackend()
    service = LiasService(config, backend)
    actions = []
    for _ in range(100):
        result = service.step()
        if result.get('action'):
            actions.append(result['action'])
        epoch = service.engine.controller.s3.epoch
        if epoch and epoch['candidate_tau'] is not None:
            return dict(role='synthetic_service_demo', hardware_executed=False,
                        actions=actions, learning_samples=len(epoch['fit']),
                        learning_complete=not service.engine.learning,
                        tau=service.engine.controller.s3.tau,
                        next_interval_seconds=service.engine.requested_interval_seconds)
    raise RuntimeError('Demo did not complete its action and learning sequence')


if __name__ == '__main__':
    print(json.dumps(run_demo(), indent=2))
