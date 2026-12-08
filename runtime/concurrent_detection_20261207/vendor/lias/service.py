"""Synchronous integration contract for a collector and verified resource actuator."""
from typing import Protocol
from .classifier import RandomForest
from .engine import Allocation, LiasEngine


class Backend(Protocol):
    """Hardware-specific work belongs here; implementations own cleanup and locks.

    collect_detection returns complete PC *rates* and monotonic timestamps.
    collect_classification pauses detection and returns one fresh full normal-
    length sample of raw *counts* in the configured feature order. It must not
    share a multiplexed detection frame. apply must enforce the total resource
    budget, complementary BE partition, and ownership before changing resources.
    """
    def collect_detection(self, features: tuple[str, ...], interval_seconds: float) -> dict: ...
    def collect_classification(self, features: tuple[str, ...], interval_seconds: float) -> dict: ...
    def read_allocation(self) -> Allocation: ...
    def apply(self, target: Allocation) -> None: ...
    def monotonic(self) -> float: ...


class LiasService:
    def __init__(self, config, backend: Backend, *, forest=None):
        self.engine = LiasEngine(config)
        self.backend = backend
        self.forest = forest
        if self.forest is None and config.model_path:
            self.forest = RandomForest(config.model_path, config.rf_features, config.model_sha256)
        if config.mode != 'I' and self.forest is None:
            raise ValueError('B/C service requires a frozen classifier')

    def step(self):
        """Run one acquisition/decision step; caller owns the loop and stop policy."""
        engine, backend, config = self.engine, self.backend, self.engine.config
        if backend.read_allocation() != engine.allocation:
            raise RuntimeError('Hardware allocation changed outside this LIAS instance')
        sample = backend.collect_detection(config.detection_features, engine.requested_interval_seconds)
        result = engine.observe(sample)
        if result['ticket'] is None:
            return result
        try:
            classification = None
            if result['ticket']['needs_rf']:
                rf = backend.collect_classification(config.rf_features, config.learning.normal_interval_seconds)
                if rf.get('valid') is not True or rf.get('full_interval') is not True:
                    raise ValueError('Classification sample failed collector validity checks')
                classification, probability = self.forest.predict(rf['counts'],
                    begin_seconds=rf['begin_seconds'], end_seconds=rf['end_seconds'],
                    observed_seconds=rf['observed_seconds'])
                result['classification'] = dict(label=classification.label, probabilities=probability)
            plan = engine.resolve(classification)
            target = Allocation(plan['to_cores'], plan['to_ways'])
            if plan['changes_resources']:
                backend.apply(target)
            actual = backend.read_allocation()
            result['action'] = engine.complete(actual, backend.monotonic())
            result['plan'] = plan
            result['next_interval_seconds'] = engine.requested_interval_seconds
            return result
        except Exception:
            engine.cancel()
            # Do not retry or continue after a possibly partial hardware action.
            raise
