import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from detection import HERE, Observers
from design import plans
from run import load_plan, cpus, Hardware, request_budget
from analyze import summarize
from perf_frames import PerfFrames


def load(p):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'plan.json';path.write_text(json.dumps(p),encoding='utf-8')
        return load_plan(path)


def frame(engine, t, value=100, valid=True):
    return dict(begin_seconds=t,end_seconds=t+1,observed_seconds=t+1.01,
                valid=valid,full_interval=True,
                rates={p:value for p in engine.config.detection_features})


class DetectionTests(unittest.TestCase):
    def test_request_budget_is_bounded_and_covers_peak_duration(self):
        p=plans()['two_lc_qps'];m=p['lcs'][1]
        budget=request_budget(p,m)
        self.assertGreater(budget,400*p['duration_seconds'])
        self.assertLess(budget+100*15,7500000)
        p=plans()['two_lc_cpu'];m=p['lcs'][1]
        self.assertEqual(request_budget(p,m),100*(p['duration_seconds']+p['warmup_seconds']+60))
    def test_all_plans_validate_without_hardware(self):
        with patch('subprocess.run',side_effect=AssertionError('Hardware touched')):
            for p in plans().values(): load(p)

    def test_one_lc_two_be_only(self):
        p=plans()['one_lc_two_be']
        self.assertEqual(len(p['lcs']),1);self.assertEqual(len(p['workers']),2)
        self.assertEqual([s['kind'] for s in p['workers']],['FM','SC'])
        self.assertEqual([e['at'] for e in p['events'] if e['kind']=='start'],[60,60])

    def test_cpu_and_llc_overlap_rejected(self):
        for key,value in [('cpus','2-4'),('mask','ff')]:
            p=plans()['two_lc_qps'];p['lcs'][1][key]=value
            with self.assertRaises(ValueError): load(p)

    def test_changed_allocation_cannot_silently_reuse_tau(self):
        p=plans()['two_lc_qps'];p['lcs'][0]['mask']='f'
        with self.assertRaisesRegex(ValueError,'matched tau'): load(p)

    def test_invalid_timeline_rejected(self):
        for event in (dict(at=5,kind='qps',target='xapian',value=100),
                      dict(at=60,kind='qps',target='unknown',value=100),
                      dict(at=60,kind='stop',target='FM')):
            p=plans()['two_lc_qps'];p['events']=[event]
            with self.assertRaises(ValueError): load(p)

    def test_per_app_state_and_observer_only(self):
        p,c=load(plans()['two_lc_qps']); observers=Observers(c)
        for t in range(50):
            for name,e in observers.engines.items():
                r=observers.observe(name,frame(e,t))
                self.assertIsNone(r['ticket'])
                json.dumps(r,allow_nan=False)
        for t in range(50,53):
            a=observers.observe('xapian',frame(observers.engines['xapian'],t,400))
            b=observers.observe('moses',frame(observers.engines['moses'],t,100))
        self.assertTrue(a['iie_policy']['alarm'])
        self.assertFalse(b['iie_policy']['alarm'])
        self.assertTrue(a['iie_new_alarm'])
        for name,e in observers.engines.items():
            self.assertFalse(e.learning)
            self.assertEqual(e.controller.s3.tau,c[name]['learning']['initial_tau'])

    def test_invalid_frame_resets_confirmation(self):
        _,c=load(plans()['one_lc_two_be']);o=Observers(c);e=o.engines['xapian']
        for t in range(50): o.observe('xapian',frame(e,t))
        for t in (50,51): o.observe('xapian',frame(e,t,400))
        o.observe('xapian',frame(e,52,valid=False))
        r=o.observe('xapian',frame(e,53,400))
        self.assertEqual(r['iie_policy']['streak'],1)
        self.assertFalse(r['iie_policy']['alarm'])

    def test_workload_and_latency_metadata_are_not_detector_inputs(self):
        _,c=load(plans()['one_lc_two_be']);a,b=Observers(c),Observers(c)
        for t in range(55):
            f=frame(a.engines['xapian'],t,400 if t>=50 else 100)
            expected=a.observe('xapian',f)
            f.update(p99_ms=999999,requested_qps=-1,event='memory')
            self.assertEqual(expected,b.observe('xapian',f))

    def test_smt_siblings_rejected_before_hardware_mutation(self):
        # Test the topology invariant against synthetic sysfs, without touching host resources.
        p,_=load(plans()['two_lc_qps'])
        h=Hardware(p,Path('.'))
        real_read=Path.read_text
        def read(path,*args,**kw):
            s=str(path).replace('\\','/')
            if s.endswith('/cpu/online'): return '0-5'
            if s.endswith('/cpu0/topology/thread_siblings_list'): return '0,3'
            return real_read(path,*args,**kw)
        with patch('run.sys.platform','linux'),patch('run.os.geteuid',return_value=0,create=True), \
             patch('run.cmd',return_value=''),patch.object(Path,'read_text',read):
            with self.assertRaisesRegex(RuntimeError,'SMT siblings'): h.preflight()

    def test_cpu_range(self):
        self.assertEqual(cpus('0-2,5'),{0,1,2,5})
        with self.assertRaises(ValueError):cpus('3-1')

    def test_partial_cleanup_failure_does_not_skip_pmu_restore(self):
        p,_=load(plans()['two_lc_qps'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);mux=root/'mux';mux.write_text('1')
            h=Hardware(p,root);h.mux_original={str(mux):'4\n'}
            bad=Mock();bad.rmdir.side_effect=OSError('injected failure');h.groups=[bad]
            errors=h.cleanup()
            self.assertTrue(errors)
            self.assertEqual(mux.read_text(),'4\n')
            self.assertFalse(json.loads((root/'restoration.json').read_text())['ok'])

    def test_existing_cache_groups_restore_masks_and_cpu_lists(self):
        p,_=load(plans()['two_lc_qps'])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);h=Hardware(p,root);h.resctrl=root/'resctrl';h.resctrl.mkdir()
            group=h.resctrl/'COS1';group.mkdir()
            (group/'schemata').write_text('L3:0=ff;1=fffff\n')
            (group/'cpus_list').write_text('0-2\n')
            expected={'schemata':'    L3:0=ff000;1=ff000\n','cpus_list':'0-2\n'}
            h.reused_original={'COS1':expected}
            self.assertFalse(h.cleanup())
            for key,value in expected.items():self.assertEqual((group/key).read_text(),value)

    def test_worker_preparation_does_not_start_load(self):
        p,_=load(plans()['two_lc_cpu'])
        with tempfile.TemporaryDirectory() as tmp, patch('run.cmd',return_value='') as command, \
             patch('run.inspect',return_value={'State':{'Running':False}}):
            h=Hardware(p,Path(tmp));h.worker(p['workers'][0],True,prepare=True)
            argv=command.call_args.args[0]
            self.assertEqual(argv[:2],['docker','create'])
            self.assertIn('--cpuset-cpus=6-7',argv)
            self.assertIn('stress-ng',argv)
            self.assertNotIn('start',argv)

    def test_perf_runtime_and_gap_are_not_silently_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'perf.txt'
            path.write_text('1.000;100;;cycles;1000000000;99.0\n'
                            '2.000;100;;cycles;1000000000;5.0\n'
                            '4.000;100;;cycles;1000000000;99.0\n')
            values=PerfFrames(path,['cycles'],10).poll()
            self.assertTrue(values[0]['valid'])
            self.assertFalse(values[1]['valid'])
            self.assertEqual(values[2]['interval_seconds'],2.)

    def test_multi_be_summary_uses_common_start(self):
        p=plans()['one_lc_two_be']
        events=[dict(at=60,kind='start',target='FM',begin_seconds=60.,acknowledged_seconds=60.1),
                dict(at=60,kind='start',target='SC',begin_seconds=60.1,acknowledged_seconds=60.4)]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,obj in [('plan.json',p),('status.json',dict(ok=True))]:
                (root/name).write_text(json.dumps(obj))
            for name,values in [('signals.jsonl',[]),('frames.jsonl',[]),('events.jsonl',events)]:
                (root/name).write_text(''.join(json.dumps(v)+'\n' for v in values))
            result=summarize(root)['applications']['xapian']['events']
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]['window'][0],60.4)


if __name__=='__main__':unittest.main()
