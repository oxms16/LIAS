"""Synthetic regression fixtures only; never used as experimental evidence."""
import ast
import math
import tempfile
import types
import unittest
from pathlib import Path
from protocol import SOURCE, DEFAULT, FORMULA, plan, case, variants
from materialize import controller_source, signals_source, engine_source, replace
from calibrate import quantile, select, signature
from replay import signals, reconstruct, score, iie_alarms, validate_index
from hardware import parameters_for, validate_plan
from summarize import resource_seconds

class FormulaTests(unittest.TestCase):
    def test_absolute_before_average(self):
        terms=signals.relative_deviations({'a':150,'b':50},{'a':100,'b':100},['a','b'])
        self.assertEqual(signals.average(terms,absolute=True),.5)
        self.assertEqual(signals.average(terms,absolute=False),0.)

    def test_zero_reference(self):
        terms=signals.relative_deviations({'a':1,'b':3},{'a':0,'b':1},['a','b'])
        self.assertEqual(signals.average(terms,absolute=True),2.)
        self.assertIsNone(signals.average({},absolute=True))

    def test_ucl_smoothed_sample_sd(self):
        detector=signals.EIE(3,.5,3,2,absolute=True,ucl_source='smoothed')
        for x in [0,2,0]:result=detector.update({'x':x})
        values=[0,1,.5];mean=.5
        sd=math.sqrt(sum((x-mean)**2 for x in values)/2)
        self.assertAlmostEqual(result['ucl'],mean+3*sd*math.sqrt(.5/1.5))

    def test_previous_reference_only(self):
        v=dict(DEFAULT,iie_features=['a'])
        frames=[];reports=[]
        for i in range(21):
            frames.append(dict(kind='main',eligible_roi=True,suppress_detector=False,valid=True,full_interval=True,
                begin_seconds=float(i),end_seconds=float(i+1),observed_seconds=i+1.01,rates={'a':100. if i<20 else 200.}))
            reports.append(dict(observed_seconds=i+.5,completed_since_last_report=1,p99_ms=1.))
        rows=reconstruct(frames,reports,['a'],v)
        self.assertIsNone(rows[19]['iie']);self.assertEqual(rows[20]['iie'],1.)

class LearningTests(unittest.TestCase):
    def setUp(self):
        self.mod=types.ModuleType('derived_controller')
        exec(compile(controller_source((SOURCE/'controller.py').read_text(encoding='utf-8')),'derived','exec'),self.mod.__dict__)

    def test_learning_beta_and_next_interval(self):
        s=self.mod.S3(1.,dict(learning_n=2,iie_k=2,beta=.25,quantile=.5))
        s.intervene(dict(id=1,verified=True,changes_resources=True,verified_seconds=0.,from_cores=3,to_cores=4,from_ways=8,to_ways=8,action_role='test'))
        for i in range(2):
            f=dict(valid=True,begin_seconds=i*.5,end_seconds=(i+1)*.5,observed_seconds=(i+1)*.5,stream_frame_id=i)
            row=s.observe(f,dict(state='observed',iie=3.,ucl_ready=True),{})
            self.assertFalse(row['ready']);self.assertFalse(row['alarm'])
        self.assertEqual(s.tau,1.5)
        f.update(begin_seconds=1.,end_seconds=2.,observed_seconds=2.,stream_frame_id=2)
        row=s.observe(f,dict(state='observed',iie=3.,ucl_ready=True),{})
        self.assertTrue(row['ready']);self.assertFalse(row['alarm'])
        f.update(begin_seconds=2.,end_seconds=3.,observed_seconds=3.,stream_frame_id=3)
        self.assertTrue(s.observe(f,dict(state='observed',iie=3.,ucl_ready=True),{})['alarm'])
        s.smooth(f);self.assertEqual(s.tau,1.875)

    def test_gap_breaks_confirmation(self):
        s=self.mod.S3(1.,dict(iie_k=2))
        for i in [0.,3.]:
            f=dict(valid=True,begin_seconds=i,end_seconds=i+1,observed_seconds=i+1,stream_frame_id=i)
            self.assertFalse(s.observe(f,dict(state='observed',iie=2.,ucl_ready=True),{})['alarm'])

class DesignTests(unittest.TestCase):
    def test_paired_learning_plan(self):
        p=plan('learning');self.assertEqual(len(p['evaluation']),24)
        for v in p['variants']:
            self.assertEqual(sum(c['variant']['id']==v['id'] for c in p['evaluation']),6)
        self.assertEqual(len({signature(v) for v in p['variants']}),1)

    def test_pc_upper_side_explicitly_blocked(self):
        p=plan('pc')
        self.assertTrue(p['variants'][-1]['blocked'])
        with self.assertRaises(ValueError):validate_plan(p)

    def test_source_drift_blocks_build(self):
        with self.assertRaises(ValueError):replace('modified','expected','new')

    def test_transformed_sources_parse(self):
        for name,transform in [('controller.py',controller_source),('signals_live.py',signals_source),('case_engine.py',engine_source)]:
            ast.parse(transform((SOURCE/name).read_text(encoding='utf-8')))

    def test_calibration_excludes_unsafe_level(self):
        rows=[dict(qps=q,seed=s,status='passed',values=[float(q)]*20,reports=[1. if q==600 else 11.]*20)
              for q in [600,1200] for s in [1,2]]
        result=select(rows,[600,1200],[1,2],.95)
        self.assertEqual(result['tau'],600.)
        with self.assertRaises(ValueError):select(rows[:-1],[600,1200],[1,2],.95)

    def test_all_events_and_normal_controls(self):
        rows=[dict(begin=i,end=i+1,valid=True,eie={'ucl':1},iie_ready=True) for i in range(50)]
        result=score(rows,[12.,32.,45.],[10.,30.],[[40.,50.]],'iie')
        self.assertEqual(result['detections'],2);self.assertEqual(result['normal_alarms'],1)
        self.assertEqual(result['unmatched_alarms'],1)
        normal=score(rows,[45.],[],[[40.,50.]],'iie')
        self.assertEqual(normal['normal_alarms_per_hour'],360.)

    def test_missing_coverage_not_miss(self):
        result=score([],[],[10.],[],'eie')
        self.assertEqual(result['events_total'],1);self.assertEqual(result['scorable'],0)

    def test_resource_integral(self):
        r=dict(roi_seconds=10.,LC_exit_seconds=20.,actions=[dict(verified_seconds=15.,to_cores=4,to_ways=10)])
        self.assertEqual(resource_seconds(r,'cores'),35.)
        self.assertEqual(resource_seconds(r,'ways'),90.)

if __name__=='__main__':unittest.main()
