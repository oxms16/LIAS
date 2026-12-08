"""Inference-only forest export, preserving sklearn float32 splits and leaf probabilities."""
from pathlib import Path
import numpy as np


class FrozenRF:
    def __init__(self, path):
        with np.load(Path(path), allow_pickle=False) as stored:
            self.a = dict(stored)

    def infer(self, x):
        x = np.asarray(x, dtype=np.float32)
        a = self.a
        if x.ndim != 2 or not np.isfinite(x).all() or (x < 0).any():
            raise ValueError('RF inputs must be a finite nonnegative matrix')
        probabilities = np.zeros((len(x), len(a['classes'])))
        votes = np.zeros_like(probabilities, dtype=np.int64)
        for root in a['offsets']:
            nodes = np.full(len(x), root, dtype=np.int64)
            while True:
                active = np.flatnonzero(a['left'][nodes] >= 0)
                if not len(active):
                    break
                current = nodes[active]
                nodes[active] = np.where(
                    x[active, a['feature'][current]] <= a['threshold'][current],
                    a['left'][current], a['right'][current])
            leaves = a['probability'][nodes]
            probabilities += leaves
            votes[np.arange(len(x)), leaves.argmax(axis=1)] += 1
        probabilities /= len(a['offsets'])
        return a['classes'][probabilities.argmax(axis=1)], probabilities, votes

    def predict(self, x):
        return self.infer(x)[0]

