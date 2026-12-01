import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'paper_remaining_20261123'))
from design import make
from prepare_login_df import profile_rows, raw_row


class PreparationProtocol(unittest.TestCase):
    def test_independent_profiles_match_new_reference_and_keep_full_tiers(self):
        spec = {'qos_ms': 15, 'cores': 3, 'ways': 8, 'threads': 10}
        rows = profile_rows(spec, make)
        self.assertEqual([r['case']['seed'] for r in rows], [6401, 6403])
        for row in rows:
            c = row['case']
            self.assertEqual(c['qps_trace'], [[0,300],[120,450],[180,600],[240,900],[300,1200]])
            self.assertEqual(c['expected_requests'], 225000)
            self.assertEqual([v['qps'] for v in c['evaluation_levels']], [300,450,600,900,1200])
            self.assertIsNone(row['tau0'])
            self.assertEqual(row['application'], spec)
        rows[0]['application']['qos_ms'] = 20
        self.assertEqual(rows[1]['application']['qos_ms'], 15)
        self.assertEqual(spec['qos_ms'], 15)

    def test_raw_RF_qualification_preserves_feature_order_and_heldout_identity(self):
        events = ['event_b', 'event_a']
        row = raw_row({'qos_ms':15}, events, make, 'RF_input_at2000_qualification', 2000)
        c = row['case']
        self.assertEqual(c['selection_events'], events)
        self.assertEqual(c['seed'], 7151)
        self.assertEqual(c['expected_requests'], 150000)
        self.assertEqual(c['stage'], 'selection')
        self.assertEqual(c['events'], [])


if __name__ == '__main__': unittest.main()
