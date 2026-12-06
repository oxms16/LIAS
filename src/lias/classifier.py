"""Portable frozen-array RF inference with explicit ordered input validation."""
import hashlib
from math import isfinite
from pathlib import Path
import numpy as np

from ._forest import FrozenRF
from .engine import Classification


class RandomForest:
    def __init__(self, path, features, sha256=None):
        self.features = tuple(features)
        if not self.features or len(set(self.features)) != len(self.features):
            raise ValueError('RF features must be a nonempty ordered unique list')
        path = Path(path)
        self.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        if sha256 is not None and self.sha256 != sha256:
            raise ValueError('RF array hash does not match configuration')
        self.forest = FrozenRF(path)
        if self.forest.a['classes'].tolist() != [0, 1, 2, 3]:
            raise ValueError('Expected RF classes [0, 1, 2, 3]')
        used = self.forest.a['feature']
        if any(v >= len(self.features) for v in used):
            raise ValueError('RF feature indices exceed configured input size')

    def predict(self, counts, *, begin_seconds, end_seconds, observed_seconds):
        """Input is raw RF counter counts, not monitoring rates or scaled features."""
        if any(p not in counts or not isinstance(counts[p], (int, float)) or
               isinstance(counts[p], bool) or not isfinite(counts[p]) or counts[p] < 0
               for p in self.features):
            raise ValueError('RF input contains missing, negative or nonfinite counts')
        x = np.asarray([[counts[p] for p in self.features]], dtype=float)
        labels, probabilities, _ = self.forest.infer(x)
        return Classification(int(labels[0]), begin_seconds, end_seconds, observed_seconds), probabilities[0].tolist()
