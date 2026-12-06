"""Model regression, relocated payload integrity, and service demonstration."""
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

from lias import LiasConfig
from lias.classifier import RandomForest

ROOT = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    def test_payload_integrity(self):
        manifest = json.loads((ROOT/'provenance/manifest.json').read_text(encoding='utf-8'))
        for item in manifest['files']:
            path = ROOT/item['path']
            with self.subTest(path=item['path']):
                self.assertTrue(path.is_file())
                self.assertEqual(path.stat().st_size, item['bytes'])
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item['sha256'])

    def test_original_frozen_rf_predictions(self):
        fixture = json.loads((ROOT/'tests/fixtures/rf_predictions.json').read_text(encoding='utf-8'))
        for app, expected in fixture['applications'].items():
            config = LiasConfig.load(ROOT/'examples/configs'/f'{app}.json')
            forest = RandomForest(config.model_path, config.rf_features, config.model_sha256)
            for counts, label, probabilities in zip(fixture['counts'], expected['labels'], expected['probabilities']):
                actual, proba = forest.predict(dict(zip(config.rf_features, counts)),
                    begin_seconds=0., end_seconds=1., observed_seconds=1.01)
                self.assertEqual(actual.label, label)
                self.assertEqual(proba, probabilities)

    def test_service_demo_completes_learning(self):
        spec = importlib.util.spec_from_file_location('service_demo', ROOT/'examples/run_service.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.run_demo()
        self.assertTrue(result['actions'])
        self.assertTrue(all(action['verified'] for action in result['actions']))
        self.assertTrue(result['learning_complete'])
        self.assertEqual(result['learning_samples'], 10)
        self.assertEqual(result['next_interval_seconds'], 1.)
        self.assertFalse(result['hardware_executed'])


if __name__ == '__main__':
    unittest.main()
