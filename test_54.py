"""Offline forward-value, sizing, accounting, outage and validation regressions."""
import asyncio, json, math, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
import engine, forward, policy, forward_validate, research
from test_501 import fixture, make_book

class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.cfg=engine.fixed_config({**engine.DEFAULT,'wallet':10000,'paper_policy':policy.FORWARD})
    def test_config_backward_compatible(self):
        self.assertEqual(engine.fixed_config({'paper_policy':policy.VALUE})['paper_policy'],policy.VALUE)
        self.assertEqual(engine.fixed_config({'forward_exposure_pct':100})['forward_exposure_pct'],30)
        self.assertEqual(engine.fixed_config({'forward_min_pct':float('nan')})['forward_min_pct'],1)
    def test_scenario_bounds_and_missing_data(self):
        args=(.65,.5,.49,.50,.01,120,5,(100,.0002,.00001),100,'UP')
        p=forward.plan(*args);self.assertTrue(0<p['horizon_s']<120)
        self.assertTrue(0<=p['low_bid']<=p['median_bid']<=p['high_bid']<=1)
        probs=[x['probability_at_horizon'] for x in p['targets']]
        self.assertEqual(probs,sorted(probs,reverse=True))
        self.assertAlmostEqual(p['edge'],p['continuation_value']-p['entry_cost_per_share'])
        self.assertIsNone(forward.plan(*args[:7],None,*args[8:]))
        self.assertIsNone(forward.plan(*args[:8],None,args[9]))
    def test_tiers_and_minimum(self):
        for edge,expected in ((.001,0),(.02,200),(.05,300),(.10,500)):
            self.assertEqual(forward.allocation(10000,10000,0,0,0,{'edge':edge},self.cfg)['budget'],expected)
        self.assertEqual(forward.allocation(10000,10000,2990,0,0,{'edge':.1},self.cfg)['budget'],0)
        self.assertEqual(forward.allocation(10000,10000,0,950,0,{'edge':.1},self.cfg)['budget'],0)
        self.assertEqual(forward.allocation(10000,10000,0,0,1790,{'edge':.1},self.cfg)['budget'],0)
        self.assertEqual(forward.allocation(10000,10000,0,0,0,{'edge':.1},dict(self.cfg,risk=1))['budget'],100)
    def test_value_not_roi(self):
        pos=dict(qty=100,end=300)
        p=dict(continuation_value=.60,settlement_probability=.54,expected_future_net=.60,horizon_s=45)
        self.assertIsNone(forward.exit_decision(pos,{'net':25,'complete':True},p,100)[0])
        self.assertIsNone(forward.exit_decision(pos,{'net':55,'complete':True},p,100)[0])
        self.assertIn('continuation',forward.exit_decision(pos,{'net':64,'complete':True},p,100)[0])
        self.assertIsNone(forward.exit_decision(pos,{'net':90,'complete':False},p,100)[0])
        self.assertIsNone(forward.exit_decision(pos,{'net':90,'complete':True},None,100)[0])
    def engine_fixture(self,d,depth=10000):
        e=engine.Engine(Path(d)/'db');e.j=engine.Journal(e.path);e.cfg=self.cfg.copy();e.s=e.j.new(e.cfg)['id'];e.running=True
        now=time.time();e.markets[('BTC',5)]=fixture(now)
        e.books={'u':make_book(now,.49,.50),'d':make_book(now,.49,.51)}
        e.books['u'].asks={.50:depth};e.books['u'].bids={.49:10000}
        e.books['d'].asks={.51:depth};e.books['d'].bids={.49:10000}
        e.spot['BTC'].extend((now-i,100+i*.001) for i in range(120,-1,-1))
        return e
    def forecast(self,*a,**k):
        k['trace'].update(contributions={},spot_proxy_probability=.75)
        return .83,.5,'test'
    def test_engine_budget_and_forward_policy(self):
        with tempfile.TemporaryDirectory() as d:
            e=self.engine_fixture(d)
            with patch('engine.forecast',self.forecast),patch('engine.research.step'):
                e.evaluate()
                self.assertTrue(e.pending)
                for p in e.pending.values():p['at']-=3
                e.evaluate()
                t=e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,))[0]
                self.assertGreaterEqual(t['cost']+t['fee'],100)
                self.assertLessEqual(t['cost']+t['fee'],500)
                detail=json.loads(t['detail']);self.assertEqual(detail['policy'],policy.FORWARD);self.assertTrue(detail['forward_plan'])
                self.assertAlmostEqual(e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash'],10000-t['cost']-t['fee'])
                # Lose fresh forecast, preserve position even at a large apparent profit.
                e.books['u'].bids={.95:10000};e.books['u'].asks={.96:10000};e.books['d'].valid=False
                e.evaluate();self.assertIsNone(e.j.rows('SELECT outcome FROM trades WHERE session=?',(e.s,))[0]['outcome'])
            e.j.db.close()
    def test_engine_rejects_tiny_fill(self):
        with tempfile.TemporaryDirectory() as d:
            e=self.engine_fixture(d,depth=20)
            with patch('engine.forecast',self.forecast),patch('engine.research.step'):
                e.evaluate()
                for p in e.pending.values():p['at']-=3
                e.evaluate()
                self.assertEqual(e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,)),[])
                self.assertIn('insufficient executable size',e.views[0]['reason'])
            e.j.db.close()
    def test_parallel_forward_pair_isolated(self):
        with tempfile.TemporaryDirectory() as d:
            e=self.engine_fixture(d);now=time.time();m=e.markets[('BTC',5)]
            sides=[(.1,'UP',.83,e.books['u']),(-.2,'DOWN',.17,e.books['d'])]
            p=dict(edge=.15,continuation_value=.7,settlement_probability=.7,expected_future_net=.6,horizon_s=45)
            research.forward_step(e,m,sides,{'UP':p},now,engine.simulate_sale)
            rows=e.j.rows('SELECT * FROM research_trades WHERE session=?',(e.s,))
            self.assertEqual({r['strategy'] for r in rows},set(research.FORWARD_NAMES))
            self.assertAlmostEqual(rows[0]['cost'],rows[1]['cost'])
            self.assertEqual(e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,)),[])
            self.assertEqual(e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash'],10000)
            e.books['u'].bids={.8:10000};e.books['u'].asks={.81:10000}
            research.forward_step(e,m,sides,{'UP':p},now,engine.simulate_sale)
            rows=e.j.rows('SELECT * FROM research_trades WHERE session=?',(e.s,))
            self.assertIsNone(next(r for r in rows if r['strategy']==research.FORWARD_NAMES[0])['pnl'])
            self.assertIsNotNone(next(r for r in rows if r['strategy']==research.FORWARD_NAMES[1])['pnl'])
            e.j.db.close()
    def test_open_market_priority(self):
        held={f'held{i}' for i in range(30)}; other={f'history{i}' for i in range(30)}
        batch=forward.settlement_batch(held|other,held,{})
        self.assertEqual((len(batch),len(set(batch)&held)),(12,8))
        self.assertEqual(len(forward.settlement_batch(held|other,held,{x:1 for x in batch})),12)
        self.assertFalse(set(batch)&set(forward.settlement_batch(held|other,held,{x:1 for x in batch})))
    def test_outage_wrong_identity_then_official_settlement(self):
        with tempfile.TemporaryDirectory() as d:
            e=self.engine_fixture(d);now=time.time();m=fixture(now-500)
            fill=engine.simulate_fill({.5:1000},200,.01)
            e.j.enter(e.s,m,'UP',.8,.5,fill,now-500,{'policy':policy.FORWARD})
            initial=e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash']
            async def run():
                attempts=[]; done=asyncio.Event(); real_sleep=asyncio.sleep
                async def fetch(url):
                    attempts.append(url)
                    if len(attempts)==1:raise OSError('offline')
                    if len(attempts)==2:return {'markets':[{'slug':'next-market','closed':True,'outcomes':['UP','DOWN'],'outcomePrices':[1,0]}]}
                    return {'markets':[{'slug':m['slug'],'closed':True,'outcomes':['UP','DOWN'],'outcomePrices':[1,0]}]}
                async def sleep(seconds):
                    if len(attempts)>=3:done.set()
                    await real_sleep(.001)
                with patch('engine.fetch',fetch),patch('engine.asyncio.sleep',sleep):
                    task=asyncio.create_task(e.settlement())
                    await asyncio.wait_for(done.wait(),1)
                    task.cancel();await asyncio.gather(task,return_exceptions=True)
                self.assertEqual(len(attempts),3)
            asyncio.run(run())
            t=e.j.rows('SELECT * FROM trades WHERE session=?',(e.s,))[0];self.assertEqual(t['outcome'],'UP')
            cash=e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash'];self.assertAlmostEqual(cash,initial+fill['qty'])
            e.j.settle(m['slug'],'UP');self.assertAlmostEqual(e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash'],cash);e.j.db.close()
    def test_validation_no_future_sample_no_observation(self):
        d=dict(books_fresh=True,up_bid=.5,down_bid=.48,up_age=0,down_age=0,fee=.01,forward_plans={'UP':{'horizon_s':45,'expected_future_net':.55}})
        r=dict(slug='test',asset='BTC',minutes=5,end=300,at=150,event='SAMPLE',payload=d)
        self.assertEqual(forward_validate.validate([r]),[])
        nxt=dict(r,at=200,payload=dict(d,up_bid=.55));self.assertEqual(forward_validate.validate([r,nxt])[0]['side_observations'],1)
if __name__=='__main__':unittest.main()
