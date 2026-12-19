import tempfile, time, unittest
from pathlib import Path
from engine import Book, Journal, DEFAULT, simulate_fill, winner, slug, forecast, entry_guard, simulate_sale

class Tests(unittest.TestCase):
    def test_prediction_history(self):
        from engine import Engine
        with tempfile.TemporaryDirectory() as path:
            e=Engine(str(Path(path)/'test.db')); e.j=Journal(e.path); e.s=e.j.session()['id']; e.cfg=DEFAULT.copy()
            now=time.time(); m={'slug':'history','asset':'BTC','minutes':5,'start':now-10,'end':now+10,'tokens':{'UP':'u','DOWN':'d'},'reason':'Missing books'}; e.views=[m]
            e.log_history(now,[]); e.log_history(now+1,[]); e.log_history(now+5,[])
            self.assertEqual(len(e.j.rows('SELECT * FROM prediction_history')),1)
            e.views=[]; e.log_history(now+15,[]); e.j.settle('history','UP'); e.j.settle('history','UP')
            self.assertEqual([r['event'] for r in e.j.rows('SELECT * FROM prediction_history ORDER BY rowid')],['SAMPLE','EXPIRED','SETTLED']); e.j.db.close()
    def test_fee_and_partial_depth(self):
        f=simulate_fill({.3:2,.4:5,.9:100},3,.05,.4)
        self.assertEqual(f['qty'],7); self.assertAlmostEqual(f['fee'],2*.05*.3*.7+5*.05*.4*.6); self.assertLess(f['total'],3)
        f=simulate_fill({.4:1000},15,.05); self.assertLessEqual(f['total'],15); self.assertGreater(f['qty'],30)
    def test_book_sequence(self):
        b=Book(); b.snapshot({'bids':[{'price':'.4','size':'2'}],'asks':[{'price':'.5','size':'4'}],'timestamp':time.time()*1000,'epoch':'a','seq':1}); self.assertTrue(b.fresh(time.time())); self.assertTrue(b.update({'side':'BUY','price':'.4','size':'3','epoch':'a','seq':2,'best_bid':'.4','best_ask':'.5'},time.time()*1000)); self.assertEqual(b.bids[.4],3); self.assertFalse(b.update({'side':'SELL','price':'.5','size':'2','epoch':'a','seq':4},time.time()*1000)); self.assertFalse(b.valid)
    def test_snapshot_freshness(self):
        now=time.time(); b=Book(); x={'bids':[{'price':'.4','size':'2'}],'asks':[{'price':'.5','size':'4'}],'timestamp':(now-5)*1000}
        b.snapshot(x,'REST'); self.assertFalse(b.fresh(now)); self.assertEqual(b.source,'REST')
        x['timestamp']=now*1000; b.snapshot(x,'REST'); self.assertTrue(b.fresh(now))
        b.snapshot(x); self.assertEqual(b.source,'WS'); self.assertTrue(b.fresh(now))
        x['asks']=[]; b.snapshot(x,'REST'); self.assertFalse(b.fresh(now))
    def test_journal(self):
        with tempfile.TemporaryDirectory() as path:
            j=Journal(str(Path(path)/'test.db')); s=j.session()['id']; m={'slug':'market','asset':'BTC','minutes':5,'end':1}; f=simulate_fill({.4:1000},15,.05)
            j.record_prediction(s,m,.7,.4,'test',0); self.assertTrue(j.enter(s,m,'UP',.7,.4,f,0,{})); self.assertFalse(j.enter(s,m,'UP',.7,.4,f,0,{})); self.assertAlmostEqual(j.session()['cash'],1000-f['total']); j.settle('market','UP'); j.settle('market','UP'); self.assertAlmostEqual(j.session()['cash'],1000-f['total']+f['qty']); self.assertEqual(j.rows('SELECT outcome FROM predictions')[0]['outcome'],'UP'); j.sample(s,1,1100); j.sample(s,2,990); self.assertAlmostEqual(j.session()['maxdd'],10); j.db.close(); j=Journal(str(Path(path)/'test.db')); self.assertEqual(j.session()['id'],s); j.db.close()
    def test_resolution_guard(self):
        e={'markets':[{'closed':False,'outcomes':'["Up","Down"]','outcomePrices':'["1","0"]'}]}; self.assertIsNone(winner(e));e['markets'][0]['closed']=True;self.assertEqual(winner(e),'UP');e['markets'][0]['outcomePrices']='["0.5","0.5"]';self.assertIsNone(winner(e))
    def test_predictive_forecast(self):
        from engine import flow_summary, profit_exit
        now=1000; u=Book(); d=Book(); u.bids=d.bids={.49:100}; u.asks=d.asks={.51:100}
        m={'target':100,'end':1060,'minutes':5,'asset':'BTC'}
        rows=[{'at':now,'usd':100,'direction':1} for _ in range(12)]
        f=flow_summary(rows,now,900)
        self.assertEqual(f['pressure'],1); self.assertEqual(f['volume'],1200)
        p,b,mode=forecast(u,d,[],[],m,now,f); self.assertGreater(p,b)
        self.assertIsNone(entry_guard(m,'UP',p,u,mode,[],0,1000,now))
        self.assertIsNone(entry_guard(m,'UP',p,u,mode,[{'asset':'BTC','side':'UP','end':1060}],5,1000,now))
        self.assertFalse(profit_exit({'complete':True,'net':6},5,10,.5,-1))
        self.assertTrue(profit_exit({'complete':True,'net':9},5,10,.7,-1))
        self.assertFalse(profit_exit({'complete':True,'net':8},5,10,.9,-1))
    def test_protective_exit(self):
        from engine import protective_exit
        f=lambda net,complete=True: {'net':net,'complete':complete}
        self.assertIn('ROI',protective_exit(f(7),5,15,.7,.2,2,20,-96))
        self.assertIn('Trailing',protective_exit(f(7),5,15,.7,-.4,4,0,0))
        self.assertIn('Trailing',protective_exit(f(7),5,15,.9,-.2,4,20,-96,.5))
        self.assertIsNone(protective_exit(f(7,False),5,15,.5,-1,4,20,-96))
        self.assertIn('Trailing',protective_exit(f(4),5,15,.2,-1,4,20,-96))
        self.assertIsNone(protective_exit(f(7),5,15,.4,1,2,0,0,.5,.03))
        self.assertIsNone(protective_exit(f(5.12),5,15,.4,-1,.12,20,-96))
    def test_early_loss_policy(self):
        from engine import loss_exit
        f=lambda net: {'net':net,'complete':True}
        self.assertIsNotNone(loss_exit(f(9),10,.45,-.5,-.4,-.05,10))
        self.assertIsNone(loss_exit(f(8),10,.45,-.5,.5,.02,10))
        self.assertIsNotNone(loss_exit(f(6),10,.7,.5,.5,.02,10))
    def test_priority_exit(self):
        from engine import protective_exit
        self.assertIn('91%',protective_exit({'net':26.22,'complete':True},13.32,28.19,.99,1,0,0,0))
        self.assertIsNone(protective_exit({'net':26.22,'complete':False},13.32,28.19,.99,1,0,0,0))
    def test_early_sale(self):
        with tempfile.TemporaryDirectory() as path:
            j=Journal(str(Path(path)/'test.db')); sid=j.session()['id']; m={'slug':'early','asset':'BTC','minutes':5,'end':300}; f=simulate_fill({.4:100},5,.05)
            self.assertTrue(j.enter(sid,m,'UP',.6,.4,f,0,{})); self.assertFalse(j.sell(sid,'early',simulate_sale({.7:1},f['qty'],.05),10,'test'))
            sale=simulate_sale({.7:100},f['qty'],.05); self.assertTrue(j.sell(sid,'early',sale,10,'test')); self.assertFalse(j.sell(sid,'early',sale,11,'test')); j.settle('early','UP')
            self.assertAlmostEqual(j.session()['cash'],1000-f['total']+sale['net']); self.assertEqual(j.rows('SELECT outcome FROM trades')[0]['outcome'],'SOLD'); j.db.close()
    def test_full_entry_window(self):
        b=Book(); b.bids={.19:100}; b.asks={.2:100}; m={'asset':'BTC','minutes':60,'end':3600}
        self.assertIsNone(entry_guard(m,'UP',.35,b,'Market + spot confirmation',[],0,1000,10))
        self.assertEqual(entry_guard(m,'UP',.35,b,'Market + spot confirmation',[],0,1000,3599),'Too close to expiration')
if __name__=='__main__':unittest.main()
