import asyncio, json, sqlite3, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from engine import Engine, Journal, DEFAULT, Book, simulate_fill, simulate_sale
import audit, decision, learning

class AdaptiveTests(unittest.TestCase):
    def test_forecast_trace_reconciles(self):
        u=Book(); d=Book(); u.bids={.49:100}; u.asks={.52:100}; d.bids={.47:100};d.asks={.50:100}
        trace={}; p,base,_=decision.forecast(u,d,[],[],{'end':1300,'target':100},1000,{'count':12,'volume':1000,'pressure':1,'large_pressure':1},trace=trace)
        self.assertAlmostEqual(base+sum(trace['contributions'].values()),p)
        decision.adjust_trace(trace,p,.6,'Adjustment')
        self.assertAlmostEqual(base+sum(trace['contributions'].values()),.6)
    def test_gate_priority(self):
        args=[True,False,0,False,False,.07,True,True,None,100]
        self.assertEqual(decision.entry_status(*args),'Checking delayed fill')
        args[6]=False; self.assertEqual(decision.entry_status(*args),'Paused')
        args[0]=False; self.assertEqual(decision.entry_status(*args),'Disabled')
    def test_audit_drain_reopen_and_queue_limit(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db'; j=Journal(path); sid=j.session()['id']
            w=audit.AuditWriter(path,capacity=2)
            self.assertTrue(w.submit(sid,'DECISION','x',1,{'action':'WAIT'}))
            self.assertTrue(w.submit(sid,'DECISION','x',2,{'action':'BUY'}))
            self.assertFalse(w.submit(sid,'DECISION','x',3,{})); self.assertEqual(w.dropped,1)
            w.start(); self.assertTrue(w.close()); self.assertEqual(w.written,2)
            self.assertEqual(len(j.rows('SELECT * FROM decision_audit')),2)
            j.db.close(); j=Journal(path); self.assertEqual(j.session()['cash'],1000); self.assertEqual(len(j.rows('SELECT * FROM decision_audit')),2);j.db.close()
    def test_validation_and_duplicates(self):
        rows=[]
        for i in range(150):
            rows.append(dict(slug=str(i),minutes=5,at=i*301,end=i*301+300,prob=.99 if i%2 else .01,baseline=.5,outcome='UP' if i%2 else 'DOWN'))
        self.assertEqual(len(learning.unique_forecasts(rows+rows)),150)
        x=learning.validate(rows+rows)[0]
        self.assertEqual(x['weight'],1)
        self.assertEqual(x['status'],'No validated improvement')
        self.assertEqual(learning.validate(rows[:20])[0]['status'],'Collecting data')
        # Holdout changes cannot affect the weight fitted from earlier rows.
        for r in rows[105:]:r['outcome']='DOWN' if r['outcome']=='UP' else 'UP'
        y=learning.validate(rows)[0]
        self.assertEqual(y['weight'],x['weight']);self.assertGreater(y['candidate_brier'],x['candidate_brier'])
    def test_reviews_partial_and_settlement(self):
        with tempfile.TemporaryDirectory() as d:
            j=Journal(Path(d)/'db');sid=j.session()['id'];m={'slug':'x','asset':'BTC','minutes':5,'end':300}
            fill=simulate_fill({.4:100},5,.05)
            self.assertTrue(j.enter(sid,m,'UP',.65,.4,fill,1,{'entry_type':'manual'},allow_multiple=True))
            lot=j.rows('SELECT rowid AS trade_id,* FROM trades')[0]
            self.assertTrue(j.sell(sid,'x',simulate_sale({.7:100},fill['qty']/2,.05),2,'Manual user override',trade_id=lot['trade_id']))
            self.assertIsNone(learning.trade_reviews(j.db,sid)[0]['hold_pnl'])
            j.settle('x','UP'); r=learning.trade_reviews(j.db,sid)
            sold=next(t for t in r if t['partial']); self.assertTrue(sold['correct']); self.assertLess(sold['exit_vs_hold'],0)
            self.assertAlmostEqual(sum(t['cost'] for t in r),fill['total'])
            self.assertAlmostEqual(sum(t['pnl'] for t in r),j.session()['cash']-1000);j.db.close()
    def test_engine_integration_offline(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db'; e=Engine(path); e.j=Journal(path);e.s=e.j.session()['id'];e.cfg=DEFAULT.copy();e.audit=audit.AuditWriter(path);e.audit.start()
            now=time.time();m=dict(slug='offline',asset='BTC',minutes=5,end=now+120,start=now-180,tokens={'UP':'u','DOWN':'d'},fee=.05,minsize=1,accept=True,target=100,title='Offline fixture',source='fixture')
            e.markets[('BTC',5)]=m
            e.evaluate();e.record_decisions();e.publish();self.assertIn('Books:',e.state['markets'][0]['decision']['reason'])
            for token in ['u','d']:
                b=Book(); b.valid=True;b.ts=time.time();b.asks={.51:1000};b.bids={.49:1000};e.books[token]=b
            e.evaluate();e.record_decisions();e.publish()
            self.assertIn('forecast_trace',e.state['markets'][0]['decision'])
            e.manual_buy('offline','UP',5)
            row=e.j.rows('SELECT rowid AS trade_id,* FROM trades')[0]
            e.manual_sell('offline',row['trade_id'],.5)
            e.j.settle('offline','UP')
            self.assertTrue(e.audit.close());self.assertGreaterEqual(len(e.j.rows('SELECT * FROM decision_audit')),2)
            e.j.db.close()

if __name__=='__main__':unittest.main()
