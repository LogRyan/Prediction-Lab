"""Probability research correctness; no public connections or real orders."""
import json, sqlite3, unittest, tempfile, time
from unittest.mock import patch
import pathlab, forward, engine, performance
import test_54
from test_501 import make_book

class PathTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.db.executescript(pathlab.SCHEMA)
        self.rec=pathlab.Recorder(self.db)
        self.market=dict(slug='btc-x',asset='BTC',minutes=5,end=225.,target=100.,fee=.02,tokens={'UP':'u','DOWN':'d'})
        self.view=dict(slug='btc-x',spot=100.,prob=.6,baseline=.5,forecast_status='live',forecast_trace={'spot_proxy_probability':.6})
    def tearDown(self):self.db.close()
    def tick(self,t,bid=.49,valid=True):
        b={'u':make_book(t,bid,bid+.01),'d':make_book(t,.49,.50)}
        for x in b.values():x.valid=valid
        self.rec.tick(t,[self.market],[self.view],b,{'BTC':(100,.0002,0)})
    def test_scenario_deterministic_monotonic(self):
        args=(.65,.5,.49,.50,.01,120,5,(100,.0002,.00001),100,'UP')
        p=pathlab.scenario(*args,.55)
        self.assertEqual(p,pathlab.scenario(*args,.55))
        targets=p['targets'];ps=[x['probability'] for x in targets]
        self.assertEqual(ps,sorted(ps,reverse=True));self.assertTrue(all(0<=v<=1 for v in ps+[p['down5'],p['recovery_probability']]))
        self.assertTrue(all(x['median_hit_s'] is None or 0<x['median_hit_s']<=p['horizon_s'] for x in targets))
        self.assertLessEqual(p['median_low_delta'],0);self.assertGreaterEqual(p['median_peak_delta'],0)
        self.assertEqual(pathlab.scenario(*args,.48)['recovery_probability'],1)
        self.assertIsNone(pathlab.scenario(*args[:7],None,*args[8:]))
        self.assertEqual(pathlab.scenario(*args,horizon_s=45)['horizon_s'],45)
    def test_break_even(self):
        for cost,rate in ((.50,.02),(.15,.05),(.99,.2),(1.,.05)):
            p=pathlab.break_even_bid(cost,rate);self.assertAlmostEqual(p-forward.fee(p,rate),cost,places=6)
        self.assertIsNone(pathlab.break_even_bid(1.01,.02))
        self.assertIsNone(pathlab.break_even_bid(.5,-.1))
    def test_path_first_hit_and_restart_dedup(self):
        for i in range(46):self.tick(i,bid=.55 if i>=10 else .49)
        r=pathlab.load(self.db);self.assertEqual(len(r),2)
        up=next(x for x in r if x['side']=='UP')
        self.assertEqual(up['status'],'complete');self.assertAlmostEqual(up['max_delta'],.06)
        self.assertEqual(up['hits']['0.05'],10);self.assertNotIn('0.1',up['hits'])
        self.assertEqual(len(up['scenario_probs']),5)
        self.rec=pathlab.Recorder(self.db)
        self.tick(0);self.assertEqual(len(self.rec.active),0)
        self.assertEqual(len(pathlab.load(self.db)),2)
    def test_gap_censored_even_after_hit(self):
        for i in range(46):self.tick(i,.55 if i>2 else .49,not 15<=i<=19)
        self.assertEqual({x['status'] for x in pathlab.load(self.db)},{'censored'})
        models,summary=pathlab.build(pathlab.load(self.db));self.assertFalse(models)
        self.assertEqual(next(r for r in summary if r['asset']=='BTC' and r['minutes']==5)['censored'],2)
    def test_wrong_period_censored(self):
        self.tick(0);self.market['end']=525
        self.tick(1)
        self.assertEqual({x['status'] for x in pathlab.load(self.db)},{'censored'})
    def test_missing_data_does_not_anchor(self):
        self.view['forecast_status']='partial';self.tick(0);self.assertFalse(self.rec.active)
        self.view['forecast_status']='live';self.tick(1,valid=False);self.assertFalse(self.rec.active)
    def synthetic(self,n=100):
        rows=[]
        for i in range(n):
            for side in ('UP','DOWN'):
                hit=i%2==0
                rows.append(dict(slug=str(i),asset='BTC',minutes=5,end=300*(i+1),phase=75,side=side,status='complete',price_band=1,signal_band=int(hit),max_delta=.12 if hit else .01,min_delta=-.01 if hit else -.09,hits={'0.03':5,'0.05':10,'0.1':20} if hit else {},scenario_probs=[.9,.9,.9,.1,.1] if hit else [.1,.1,.1,.1,.9]))
        return rows
    def test_chronological_grouping(self):
        r=pathlab.fit_group(self.synthetic(),5)
        self.assertEqual((r['fit'],r['holdout'],r['unique']),(70,30,100))
        self.assertEqual(r['scenario_markets'],30);self.assertAlmostEqual(r['scenario_brier'][1],.01)
        self.assertTrue(r['validated'])
        self.assertLess(r['candidate_brier'][1],r['baseline_brier'][1])
        models,_=pathlab.build(self.synthetic())
        a=pathlab.estimate(models,'BTC',5,75,.50,.7,.5,.05)
        self.assertEqual(a['status'],'Holdout-tested conditional');self.assertGreater(a['targets'][1]['probability'],.5)
        self.assertIsNone(pathlab.estimate(models,'BTC',5,None,.5,.7,.5))
        a=pathlab.estimate(models,'BTC',5,75,.97,.7,.5,.05)
        self.assertEqual(a['targets'][1]['probability'],0)
    def test_small_sample_not_validated(self):
        r=pathlab.fit_group(self.synthetic(30),5)
        self.assertFalse(r['validated'])
        self.assertEqual(r['assessment'],'Collecting data')
    def test_overlapping_market_embargo(self):
        rows=self.synthetic(100)
        for r in rows:r['end']=float(r['slug'])*60
        x=pathlab.fit_group(rows,5)
        self.assertLess(x['fit'],70);self.assertEqual(x['holdout'],30)
    def test_diagnostics_integration_and_no_policy_change(self):
        with tempfile.TemporaryDirectory() as d:
            f=test_54.ForwardTests();f.setUp();e=f.engine_fixture(d)
            with patch('engine.forecast',f.forecast),patch('engine.research.step'):
                e.evaluate()
                first=e.views[0]['path_estimates']['UP']
                self.assertEqual(first['break_even_basis'],'New entry')
                self.assertGreater(first['break_even_bid'],.50)
                for q in e.pending.values():q['at']-=3
                e.evaluate()
                e.evaluate()
                self.assertEqual(e.views[0]['path_estimates']['UP']['break_even_basis'],'Held')
                e.books['d'].valid=False;e.evaluate()
                self.assertNotIn('path_estimates',e.views[0])
                self.assertEqual(len(e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,))),1)
            stats=performance.collect(e.path,e.s);self.assertIn('path_summary',stats)
            self.assertNotIn('path_models',performance.collect(e.path,e.s,False));e.j.db.close()
