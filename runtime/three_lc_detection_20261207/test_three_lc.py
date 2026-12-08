"""Synthetic offline checks; fixtures are not physical calibration evidence."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import importlib.util
import sys
import unittest
from unittest.mock import patch,Mock

import calibration
import run
from analyze import summarize
from design import HERE,all_plans,apps


def write(path,value):path.write_text(json.dumps(value)+'\n')


def fixture(root,fail_high=False):
    (root/'configs').mkdir();(root/'plans').mkdir();folders=[]
    for app in apps():shutil.copyfile(HERE/app['config'],root/app['config'])
    for name,p in all_plans().items():
        write(root/'plans'/(name+'.json'),p)
        if not name.startswith('profile_'):continue
        folder=root/name;folder.mkdir();folders.append(folder)
        write(folder/'plan.json',p);write(folder/'audit.json',{'passed':True})
        (folder/'frames.jsonl').write_text('{}\n')
        (folder/'signals.jsonl').write_text(''.join(json.dumps(dict(begin_seconds=t,end_seconds=t+1,
            signals=dict(state='observed',ucl_ready=True,iie=.1)))+'\n' for t in range(40,88)))
        bad=fail_high and p['calibration_level_qps']==max(calibration.GRID[p['lcs'][0]['name']]) and p['seed']==7153
        (folder/'reports.jsonl').write_text(''.join(json.dumps(dict(observed_seconds=t,
            raw_report='0\nRPS:100\n'+str(20000000 if bad else 9000000)))+'\n' for t in range(42,89,2)))
    return folders


class ThreeLCTests(unittest.TestCase):
    def test_partition_and_timeline(self):
        plan=all_plans()['three_lc_qps_up_down'];used=set();mask=0
        for app in plan['lcs']:
            own=run.cpus(app['cpus']);bits=int(app['mask'],16)
            self.assertFalse(used&own);self.assertFalse(mask&bits)
            self.assertEqual(len(own),3);self.assertEqual(bits.bit_count(),6)
            used|=own;mask|=bits
        self.assertEqual(len(plan['events']),12)
        self.assertEqual([e['at'] for e in plan['events']],[60,90,150,180,240,270,330,330,330,360,360,360])
        self.assertFalse(plan['workers'])

    def test_profiles_use_placeholder_not_old_tau(self):
        plans=all_plans()
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plan.json'
            for name,p in plans.items():
                if name.startswith('profile_'):
                    write(path,p);_,configs=run.load_plan(path)
                    self.assertEqual(next(iter(configs.values()))['learning']['initial_tau'],0)
        self.assertEqual(sum(name.startswith('profile_') for name in plans),12)

    def test_evaluation_rejects_unregistered_tau(self):
        p=all_plans()['three_lc_qps_up_down'];p.pop('calibration_registry')
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'plan.json';write(path,p)
            with self.assertRaisesRegex(ValueError,'registry'):run.load_plan(path)

    def test_freeze_binds_all_three_and_chooses_highest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folders=fixture(root)
            with patch.object(calibration,'HERE',root),patch.object(run,'HERE',root):
                result=calibration.freeze(folders)
                plan,configs=run.load_plan(root/'plans/three_lc_qps_up_down.json')
                self.assertEqual(len(configs),3)
                for app,record in result['applications'].items():
                    self.assertEqual(record['selected_qps'],max(calibration.GRID[app]))
                    self.assertAlmostEqual(record['tau'],.1)
                    self.assertFalse(record['evaluation_used'])
                    self.assertEqual(configs[app]['resources']['initial_ways'],6)

    def test_failed_high_level_falls_back_to_tested_low(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folders=fixture(root,fail_high=True)
            with patch.object(calibration,'HERE',root):
                result=calibration.freeze(folders)
                for app,r in result['applications'].items():self.assertEqual(r['selected_qps'],min(calibration.GRID[app]))

    def test_missing_repeat_and_duplicate_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folders=fixture(root)
            with patch.object(calibration,'HERE',root):
                with self.assertRaisesRegex(ValueError,'Missing'):calibration.freeze(folders[:-1])
                with self.assertRaisesRegex(ValueError,'Duplicate'):calibration.freeze(folders+[folders[0]])

    def test_evaluation_cannot_enter_calibration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=all_plans()['three_lc_qps_up_down'];write(root/'plan.json',p)
            with self.assertRaisesRegex(ValueError,'separate'):calibration.profile_observations(root)

    def test_changed_frozen_config_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);folders=fixture(root)
            with patch.object(calibration,'HERE',root),patch.object(run,'HERE',root):
                calibration.freeze(folders)
                path=root/'calibration/configs/xapian.json';data=json.loads(path.read_text());data['learning']['initial_tau']=.8;write(path,data)
                with self.assertRaisesRegex(ValueError,'hash mismatch'):run.load_plan(root/'plans/three_lc_qps_up_down.json')

    def test_img_launch_uses_its_native_adapter(self):
        plan=all_plans()['three_lc_qps_up_down'];app=plan['lcs'][2]
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);(out/'img-dnn').mkdir();h=run.Hardware(plan,out)
            h.qps=Mock();h.pids=Mock(return_value=[123]);process=Mock()
            with patch.object(run.subprocess,'Popen',return_value=process) as launch, \
                 patch.object(Path,'read_bytes',return_value=('LIAS_CONCURRENT_OWNER='+h.owner).encode()+b'\0'):
                h.launch_lc(app)
                command=launch.call_args.args[0]
                self.assertIn(app['root']+'/img-dnn_integrated',command)
                self.assertIn('-f',command)
                self.assertNotIn('-num-tasks',command)
            for log in h.logs:log.close()

    def test_downshift_response_is_not_a_normal_false_alarm(self):
        plan=all_plans()['three_lc_qps_up_down']
        events=[dict(e,begin_seconds=e['at']+.01,acknowledged_seconds=e['at']+.1) for e in plan['events']]
        data=[]
        for t in (40,91,92,93,137):
            data.append(dict(application='xapian',begin_seconds=t,end_seconds=t+1,observed_seconds=t+1.01,
                signals=dict(ucl_ready=True,state='observed',eie_new_alarm=t in (92,137),eie_alarm=t in (92,137)),
                iie_policy=dict(ready=True,above=t==92,alarm=t==92),iie_new_alarm=t==92,
                channels={'stall2_per_instruction':{}}))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);write(root/'plan.json',plan)
            for name,records in [('signals.jsonl',data),('events.jsonl',events)]:
                (root/name).write_text(''.join(json.dumps(r)+'\n' for r in records))
            result=summarize(root)['applications']['xapian']
            self.assertEqual(result['normal_new_confirmations']['EIE'],1)
            self.assertEqual(result['normal_new_confirmations']['IIE'],0)
            down=next(e for e in result['events'] if e['role']=='individual_down')
            self.assertTrue(down['channels']['IIE']['new_confirmation'])


if __name__=='__main__':unittest.main()
