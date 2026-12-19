"""5.3 deterministic configuration, value, rank, learning and replay tests."""
import json,time,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import adaptive,engine,policy,learning,replay53
from test_501 import fixture,make_book

class TestAdaptive(unittest.TestCase):
    def test_config(self):
        c=engine.fixed_config({'risk':2,'stop':True,'drawdown':3,'edge':7,'delay':3750,'minimum':4,'min_roi':15,'min_profit':1,'take_profit':33,'wallet':10000,'assets':['BTC','fake'],'durations':[5,99],'paper_sizing':'Adaptive risk','paper_min_edge_pp':.75})
        self.assertEqual((c['risk'],c['stop'],c['drawdown'],c['edge'],c['delay'],c['minimum'],c['min_roi'],c['min_profit'],c['take_profit']),(2,True,3,7,3750,4,15,1,33))
        self.assertEqual(c['assets'],['BTC']);self.assertEqual(c['durations'],[5]);self.assertEqual(c['paper_sizing'],'Adaptive risk')
        alloc=engine.paper_allocation(10000,10000,0,.9,.5,.01,120,5,False,dict(c,paper_target_pct=8,paper_sizing='Target allocation'))
        self.assertLessEqual(alloc['budget'],200)
    def test_value_and_memory(self):
        p=dict(qty=100,at=0,end=300,minutes=5)
        self.assertIsNone(adaptive.exit_value(p,{'complete':True,'net':80},70,.95,.94,10,0,0,40,'91% probability profit exit')[0])
        reason,e=adaptive.exit_value(p,{'complete':True,'net':95},70,.85,.85,25,0,0,40)
        self.assertIn('value sale',reason);self.assertAlmostEqual(e['advantage'],10)
        rows=[{'outcome':'SOLD','pnl':2,'side':'UP','detail':json.dumps({'partial':True,'exit':{'at':11}})},{'outcome':'SOLD','pnl':-3,'side':'UP','detail':json.dumps({'exit':{'at':12,'reason':'loss'}})}]
        m=adaptive.market_memory(rows);self.assertEqual((m['purchases'],m['closed_purchases'],m['realized'],m['last_exit']),(1,1,-1,'loss'))
    def test_rank_and_profile_discount(self):
        self.assertGreater(adaptive.rank(.8,.75,.5,.01,100,100,5,0,10000),adaptive.rank(.8,.75,.5,.04,20,100,5,500,10000))
        self.assertEqual(adaptive.size_factor(.1),1)
        self.assertEqual(adaptive.size_factor(.1,{'fit':40,'holdout':20,'model':.18,'market':.16}),.75)
        self.assertEqual(adaptive.size_factor(.1,{'fit':39,'holdout':20,'model':.18,'market':.16}),1)
    def test_feed_health_retry(self):
        f=adaptive.FeedHealth();f.observe('x','live',0);f.observe('x','partial',5);f.observe('x','live',15)
        self.assertEqual(f.report('x',20)['degraded_s'],10);self.assertEqual(f.report('x',20)['transitions'],2)
        self.assertLess(adaptive.metadata_interval(10,0,300,False,0),adaptive.metadata_interval(100,0,300,False,0))
        self.assertGreater(adaptive.metadata_interval(10,0,300,False,3),adaptive.metadata_interval(10,0,300,False,0))
    def test_profiles_embargo_not_promoted(self):
        rows=[dict(slug=str(i),asset='BTC',minutes=5,at=i*400,end=i*400+300,prob=.7,baseline=.6,outcome='UP' if i%2 else 'DOWN') for i in range(90)]
        report=learning.market_profiles(rows);self.assertEqual(len(report),12);b=report[0]
        self.assertEqual(b['n'],90);self.assertGreaterEqual(b['fit'],40);self.assertGreaterEqual(b['holdout'],20)
        self.assertNotEqual(b['status'],'Promoted')
    def test_ranked_engine_commits_stronger_first_and_honors_cap(self):
        with tempfile.TemporaryDirectory() as d:
            e=engine.Engine(Path(d)/'db');e.j=engine.Journal(e.path);e.cfg=engine.fixed_config({**engine.DEFAULT,'wallet':10000,'paper_policy':policy.ADAPTIVE,'paper_target_pct':8});e.s=e.j.new(e.cfg)['id'];e.running=True
            now=time.time()
            for asset,slug,up,down in [('BTC','a','u','d'),('ETH','b','u2','d2')]:
                m=dict(fixture(now),asset=asset,slug=slug,tokens={'UP':up,'DOWN':down})
                e.markets[(asset,5)]=m;e.books[up]=make_book(now,.49,.50);e.books[up].asks={.5:10000};e.books[down]=make_book(now,.49,.51);e.books[down].asks={.51:10000};e.spot[asset].append((now,100))
            def forecast(*a,**k):
                k['trace'].update(contributions={},spot_proxy_probability=None)
                return (.65 if a[4]['asset']=='BTC' else .85),.5,'test'
            with patch('engine.forecast',forecast),patch('engine.research.step'):
                e.evaluate()
                for p in e.pending.values():p['at']-=2
                e.evaluate()
            trades=e.j.rows('SELECT * FROM trades WHERE session=? ORDER BY rowid',(e.s,))
            self.assertEqual([r['asset'] for r in trades],['ETH','BTC'])
            self.assertTrue(all(t['cost']+t['fee']<=800 for t in trades))
            self.assertEqual(json.loads(trades[0]['detail'])['rank'],1)
            self.assertAlmostEqual(e.j.rows('SELECT cash FROM sessions WHERE id=?',(e.s,))[0]['cash'],10000-sum(r['cost']+r['fee'] for r in trades))
            e.j.db.close()
    def test_session_settings_and_active_ledger_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            e=engine.Engine(Path(d)/'db');e.j=engine.Journal(e.path);e.s=e.j.session()['id'];e.cfg=engine.DEFAULT.copy()
            e.commands.put(('start',{'risk':1.5,'stop':True,'drawdown':3,'paper_policy':policy.ADAPTIVE}))
            e.command_loop()
            stored=json.loads(e.j.session()['settings'])
            self.assertEqual((stored['risk'],stored['stop'],stored['drawdown']),(1.5,True,3))
            e.evaluate();self.assertEqual(e.active_ledger,[])
            now=time.time();m=fixture(now);fill=engine.simulate_fill({.5:100},10,.01)
            e.j.enter(e.s,m,'UP',.6,.5,fill,now,{},allow_multiple=True)
            e.evaluate();self.assertEqual(len(e.active_ledger),1)
            e.j.settle(m['slug'],'UP')
            e.evaluate();self.assertEqual(e.active_ledger[0]['outcome'],'UP')
            e.j.db.close()
    def test_replay_skips_missing_or_future_quotes(self):
        row={'at':30,'payload':{'prob':.8,'baseline':.7,'books_fresh':True,'fee':.01,'up_age':99,'down_age':0,'depth':{'UP':{'bids':[[.49,100]],'asks':[[.5,100]]},'DOWN':{'bids':[[.49,100]],'asks':[[.51,100]]}}}}
        self.assertIsNone(replay53.snapshot(row))
        row['payload']['up_age']=-4
        self.assertIsNone(replay53.snapshot(row))
        row['payload']['up_age']=.5
        self.assertIsNotNone(replay53.snapshot(row))
    def test_snapshot_replay_determinism_and_no_unresolved_payout(self):
        def row(at,event='SAMPLE',outcome=None):
            return dict(slug='test',asset='BTC',minutes=5,end=300,at=at,event=event,payload={'outcome':outcome} if event=='SETTLED' else {'prob':.8,'baseline':.65,'fee':.01,'target':100,'running':True,'accept':True,'books_fresh':True,'up_age':.1,'down_age':.1,'minsize':1,'depth':{'UP':{'bids':[[.49,10000]],'asks':[[.5,10000]]},'DOWN':{'bids':[[.49,10000]],'asks':[[.51,10000]]}},'context':{'signals':{'BTC':{'price':100,'age':.1,'returns':{}}}}})
        data=[row(30),row(60)]
        a=replay53.run(data);self.assertEqual(a,replay53.run(data))
        self.assertGreater(a['strategies'][policy.ADAPTIVE]['entries'],0);self.assertEqual(a['strategies'][policy.ADAPTIVE]['realized'],0)
        b=replay53.run(data+[row(301,'SETTLED','UP')]);self.assertGreater(b['strategies'][policy.ADAPTIVE]['realized'],0)
        self.assertEqual(b['strategies'][policy.ADAPTIVE]['open'],0)

if __name__=='__main__':unittest.main()
