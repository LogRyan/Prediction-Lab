"""Offline paper allocation regression tests."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from engine import Engine,Journal,DEFAULT,paper_allocation,edge_fill,fixed_config
from test_501 import fixture,make_book

class AllocationTests(unittest.TestCase):
    def test_target_vs_legacy(self):
        args=(10000,10000,0,.52,.50,.02,150,5,False)
        target=paper_allocation(*args,DEFAULT)
        self.assertAlmostEqual(target['budget'],200)
        self.assertAlmostEqual(target['legacy_budget'],8.531733333333342)
        legacy=paper_allocation(*args,{**DEFAULT,'paper_sizing':'Legacy adaptive'})
        self.assertAlmostEqual(legacy['budget'],target['legacy_budget'])
    def test_caps_scale_and_speculation(self):
        def alloc(cash,exposure,scale=False,spec=False,spec_exposure=0):
            return paper_allocation(cash,10000,exposure,.6,.5,.02,150,5,scale,DEFAULT,spec,spec_exposure)['budget']
        self.assertAlmostEqual(alloc(10000,1790),10)
        self.assertAlmostEqual(alloc(10000,1800),0)
        self.assertAlmostEqual(alloc(2000,0),40)
        self.assertAlmostEqual(alloc(10000,0,True),100)
        self.assertLessEqual(alloc(10000,0,spec=True),2.01)
        self.assertEqual(alloc(10000,0,spec=True,spec_exposure=100),0)
        self.assertLessEqual(paper_allocation(10000,10000,0,.7,.5,.01,150,5,False,{**DEFAULT,'paper_target_pct':8})['budget'],800)
    def test_budget_settings_preserved_and_validated(self):
        cfg=fixed_config({'paper_target_pct':3.5,'paper_sizing':'Legacy adaptive','paper_min_edge_pp':.5})
        self.assertEqual((cfg['paper_target_pct'],cfg['paper_sizing'],cfg['paper_min_edge_pp']),(3.5,'Legacy adaptive',.5))
        cfg=fixed_config({'paper_target_pct':float('nan'),'paper_min_edge_pp':0,'paper_sizing':'invalid'})
        self.assertEqual((cfg['paper_target_pct'],cfg['paper_min_edge_pp'],cfg['paper_sizing']),(2,1,'Target allocation'))
    def test_depth_and_marginal_edge(self):
        f=edge_fill({.5:30,.52:500,.6:500},200,.05,.6,.53,.01)
        self.assertEqual(f['qty'],30);self.assertLess(f['total'],200)
        self.assertTrue(all(.53-(p+.05*p*(1-p))>=.01 for p,q in f['levels']))
        self.assertEqual(edge_fill({.5:500},200,.05,.6,.50,.01)['qty'],0)
    def test_full_engine_10k_entry(self):
        with tempfile.TemporaryDirectory() as d:
            e=Engine(Path(d)/'db');e.j=Journal(e.path);e.cfg=fixed_config({**DEFAULT,'wallet':10000});e.s=e.j.new(e.cfg)['id'];e.running=True
            now=time.time();m=fixture(now);e.markets[('BTC',5)]=m
            u=make_book(now,.49,.50);u.asks={.5:1000};down=make_book(now,.49,.51);down.asks={.51:1000}
            e.books={'u':u,'d':down};e.spot['BTC'].append((now,100));e.calibration_at=now
            def forecast(*a,**k):
                k['trace'].update(contributions={},spot_proxy_probability=None)
                return .70,.50,'test'
            with patch('engine.forecast',forecast),patch('engine.research.step'):
                e.evaluate();self.assertEqual(e.views[0]['reason'],'Checking delayed fill')
                e.pending[m['slug']]['at']-=2
                e.evaluate()
            trades=e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,))
            self.assertEqual(len(trades),1); cost=trades[0]['cost']+trades[0]['fee']
            self.assertGreater(cost,199.9);self.assertLessEqual(cost,200)
            self.assertAlmostEqual(e.j.db.execute('SELECT cash FROM sessions WHERE id=?',(e.s,)).fetchone()[0],10000-cost)
            self.assertEqual(json.loads(trades[0]['detail'])['allocation']['mode'],'Target allocation')
            e.j.db.close()

if __name__=='__main__':unittest.main()
