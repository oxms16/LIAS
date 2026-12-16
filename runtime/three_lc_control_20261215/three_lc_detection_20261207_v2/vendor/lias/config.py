"""Validated configuration; online settings deliberately have no latency input."""
from dataclasses import asdict, dataclass, fields
import hashlib
import json
from math import isfinite
from pathlib import Path


def _positive(name, value, *, integer=False, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f'{name} must be a finite number')
    if value < 0 or (not allow_zero and value == 0) or (integer and not isinstance(value, int)):
        raise ValueError(f'Invalid {name}: {value!r}')


def _names(name, values):
    if isinstance(values, str) or not values or any(not isinstance(p, str) or not p.strip() for p in values):
        raise ValueError(f'{name} requires nonempty counter names')
    if len(set(values)) != len(values):
        raise ValueError(f'{name} contains duplicate counters')
    return tuple(values)


@dataclass(frozen=True)
class DetectionConfig:
    reference_samples: int = 20
    ucl_window: int = 20
    alpha: float = .3
    limit: float = 3.
    eie_confirmation: int = 3
    iie_confirmation: int = 3
    gap_tolerance_seconds: float = .05

    def __post_init__(self):
        for name in ('reference_samples', 'ucl_window', 'eie_confirmation', 'iie_confirmation'):
            _positive(name, getattr(self, name), integer=True)
        if self.ucl_window < 2:
            raise ValueError('ucl_window must be at least two')
        _positive('alpha', self.alpha)
        if self.alpha >= 1:
            raise ValueError('alpha must be below one')
        _positive('limit', self.limit)
        _positive('gap_tolerance_seconds', self.gap_tolerance_seconds, allow_zero=True)


@dataclass(frozen=True)
class AuxiliaryConfig:
    features: tuple[str, ...] = ('resource_stalls.any', 'cycle_activity.stalls_l1d_miss')
    denominator: str = 'instructions'
    reference_samples: int = 20
    ucl_window: int = 20
    alpha: float = .3
    limit: float = 3.
    confirmation: int = 3
    denominator_floor: float = 1.
    epsilon: float = 1e-6

    def __post_init__(self):
        object.__setattr__(self, 'features', _names('auxiliary.features', self.features))
        if not isinstance(self.denominator, str) or not self.denominator.strip():
            raise ValueError('auxiliary.denominator must be a counter name')
        DetectionConfig(self.reference_samples, self.ucl_window, self.alpha, self.limit,
                        self.confirmation, self.confirmation)
        _positive('auxiliary.denominator_floor', self.denominator_floor)
        _positive('auxiliary.epsilon', self.epsilon, allow_zero=True)


@dataclass(frozen=True)
class LearningConfig:
    initial_tau: float
    samples: int = 10
    quantile: float = .95
    beta: float = .5
    normal_interval_seconds: float = 1.
    learning_interval_seconds: float = .5

    def __post_init__(self):
        _positive('initial_tau', self.initial_tau, allow_zero=True)
        _positive('learning.samples', self.samples, integer=True)
        for name in ('quantile', 'beta'):
            _positive(name, getattr(self, name))
            if getattr(self, name) > 1:
                raise ValueError(f'{name} must be at most one')
        for name in ('normal_interval_seconds', 'learning_interval_seconds'):
            _positive(name, getattr(self, name))
        ratio = self.normal_interval_seconds / self.learning_interval_seconds
        if ratio < 1 or not isfinite(ratio) or not ratio.is_integer():
            raise ValueError('normal interval must be an integer multiple of learning interval')


@dataclass(frozen=True)
class ResourceConfig:
    initial_cores: int = 3
    initial_ways: int = 8
    max_cores: int = 6
    max_ways: int = 12
    iie_cpu_step: int = 1
    cpu_small_step: int = 1
    cpu_large_step: int = 2
    cache_small_step: int = 2
    cache_large_step: int = 4
    growth_boundary: float = 1.

    def __post_init__(self):
        for f in fields(self):
            _positive(f.name, getattr(self, f.name), integer=f.name != 'growth_boundary')
        if self.initial_cores > self.max_cores or self.initial_ways > self.max_ways:
            raise ValueError('initial allocation exceeds resource limits')


@dataclass(frozen=True)
class LiasConfig:
    application: str
    eie_features: tuple[str, ...]
    iie_features: tuple[str, ...]
    learning: LearningConfig
    detection: DetectionConfig = DetectionConfig()
    auxiliary: AuxiliaryConfig = AuxiliaryConfig()
    resources: ResourceConfig = ResourceConfig()
    mode: str = 'C'
    rf_features: tuple[str, ...] = ()
    model_path: str | None = None
    model_sha256: str | None = None
    schema_version: int = 1

    def __post_init__(self):
        if not isinstance(self.application, str) or not self.application.strip():
            raise ValueError('application is required')
        for name, kind in (('learning', LearningConfig), ('detection', DetectionConfig),
                           ('auxiliary', AuxiliaryConfig), ('resources', ResourceConfig)):
            if not isinstance(getattr(self, name), kind):
                raise ValueError(f'{name} must be {kind.__name__}')
        for name in ('eie_features', 'iie_features'):
            object.__setattr__(self, name, _names(name, getattr(self, name)))
        if self.rf_features:
            object.__setattr__(self, 'rf_features', _names('rf_features', self.rf_features))
        else:
            object.__setattr__(self, 'rf_features', ())
        if self.mode not in ('B', 'I', 'C') or self.schema_version != 1:
            raise ValueError('Expected mode B/I/C and schema_version 1')
        if self.model_path and not self.rf_features:
            raise ValueError('A model requires ordered rf_features')
        if self.model_sha256 and (len(self.model_sha256) != 64 or
                any(c not in '0123456789abcdef' for c in self.model_sha256)):
            raise ValueError('model_sha256 must be a lowercase SHA256 digest')

    @property
    def detection_features(self):
        return tuple(dict.fromkeys((*self.eie_features, *self.iie_features,
                                   *self.auxiliary.features, self.auxiliary.denominator)))

    def to_dict(self):
        return asdict(self)

    @property
    def fingerprint(self):
        data = self.to_dict()
        # A content-addressed model has the same identity after moving the checkout.
        if self.model_sha256:
            data['model_path'] = None
        raw = json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False)
        return hashlib.sha256(raw.encode()).hexdigest()

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        for name, kind in (('detection', DetectionConfig), ('auxiliary', AuxiliaryConfig),
                           ('resources', ResourceConfig), ('learning', LearningConfig)):
            if name in data:
                try:
                    data[name] = kind(**data[name])
                except TypeError as error:
                    raise ValueError(f'Invalid {name} configuration: {error}') from error
        try:
            return cls(**data)
        except TypeError as error:
            raise ValueError(f'Invalid LIAS configuration: {error}') from error

    @classmethod
    def load(cls, path):
        """Model paths are relative to the config file, never to the shell cwd."""
        path = Path(path).resolve()
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        if data.get('model_path'):
            data['model_path'] = str((path.parent / data['model_path']).resolve())
        return cls.from_dict(data)
