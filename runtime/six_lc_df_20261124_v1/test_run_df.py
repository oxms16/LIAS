import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'paper_remaining_20261123'))
from design import make
from run_df import f_rows, wait_for_preparation


class FormalProtocol(unittest.TestCase):
    def applications(self):
        return {a: {'initial_tau': .3, 'system_low_qps': q, 'qos_ms': 15}
                for a, q in [('masstree',125),('specjbb',1600),('login',300)]}

    def test_F_matrix_has_exact_new_apps_modes_seeds_and_rotation(self):
        apps = self.applications(); rows = f_rows(apps, make)
        self.assertEqual(len(rows),27)
        self.assertEqual(len({r['case']['id'] for r in rows}),27)
        self.assertEqual(Counter(r['case']['application'] for r in rows), {'masstree':9,'specjbb':9,'login':9})
        for r in rows:
            c=r['case']; self.assertEqual(c['qps_trace'], [[0,apps[c['application']]['system_low_qps']]])
            self.assertEqual(c['events'], []); self.assertIsNone(c['BE'])
            self.assertEqual(c['end_seconds'],120)
            self.assertEqual(c['seed'] in (6601,6603,6605),True)
        for app in apps:
            for seed, first in [(6601,'off'),(6603,'EIE+A+RF'),(6605,'full')]:
                group=[r['case']['variant'] for r in rows if r['case']['application']==app and r['case']['seed']==seed]
                self.assertEqual(set(group),{'off','EIE+A+RF','full'}); self.assertEqual(group[0],first)

    def test_missing_calibration_blocks_F_inputs(self):
        apps=self.applications(); apps['login']['initial_tau']=None
        with self.assertRaises(AssertionError): f_rows(apps,make)

    def test_failed_preparation_blocks_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'status.json').write_text(json.dumps({'state':'needs_attention','failure':'coverage'}))
            with self.assertRaisesRegex(RuntimeError,'preparation failed'):
                wait_for_preparation(root,0,lambda p:json.loads(p.read_text()),lambda *a,**k:None)

    def test_build_without_pidfd_waits_for_real_qualification_before_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); (root/'status.json').write_text(json.dumps({'state':'running'}))
            class Waiter:
                def wait(self,timeout):
                    (root/'qualification.json').write_text(json.dumps({'passed':True,'source_identity':{'f':'sha'}}))
                    return 0
                def poll(self): return 0
            with patch('run_df.os',SimpleNamespace()), patch('run_df.subprocess.Popen',return_value=Waiter()) as start:
                q=wait_for_preparation(root,123,lambda p:json.loads(p.read_text()),lambda *a,**k:None)
            self.assertTrue(q['passed'])
            self.assertEqual(start.call_args.args[0][1],'--pid=123')


if __name__=='__main__': unittest.main()
