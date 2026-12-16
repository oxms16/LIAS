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
        assert x.ndim == 2 and x.shape[1] == 10 and np.isfinite(x).all() and (x >= 0).all()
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


def export_forest(model, path):
    assert model.n_features_in_ == 10 and model.classes_.tolist() == [0, 1, 2, 3]
    offsets, left, right, feature, threshold, probability = [], [], [], [], [], []
    offset = 0
    for estimator in model.estimators_:
        tree = estimator.tree_
        offsets.append(offset)
        left.extend(np.where(tree.children_left >= 0, tree.children_left + offset, -1))
        right.extend(np.where(tree.children_right >= 0, tree.children_right + offset, -1))
        feature.extend(tree.feature)
        threshold.extend(tree.threshold)
        values = tree.value[:, 0, :]
        probability.extend(values / values.sum(axis=1, keepdims=True))
        offset += tree.node_count
    np.savez_compressed(path, offsets=np.asarray(offsets, dtype=np.int64),
                        left=np.asarray(left, dtype=np.int64), right=np.asarray(right, dtype=np.int64),
                        feature=np.asarray(feature, dtype=np.int64), threshold=np.asarray(threshold),
                        probability=np.asarray(probability), classes=model.classes_)
