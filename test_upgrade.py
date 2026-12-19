import unittest,tempfile,sqlite3,time
from pathlib import Path
from engine import Journal,simulate_fill,simulate_sale,Book,speculative_candidate
class Upgrade(unittest.TestCase):
 def test_migrate_reenter_settle(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'db'; j=Journal(path); sid=j.session()['id']; m={'slug':'btc','asset':'BTC','minutes':60,'end':3600}; f=simulate_fill({.4:100},5,.05)
   self.assertTrue(j.enter(sid,m,'UP',.6,.4,f,1,{})); sale=simulate_sale({.7:100},f['qty'],.05); self.assertTrue(j.sell(sid,'btc',sale,2,'manual'))
   j.db.execute('DROP INDEX one_open_position'); j.db.execute('ALTER TABLE trades RENAME TO old'); j.db.execute('CREATE TABLE trades(session INTEGER, slug TEXT, asset TEXT, minutes INTEGER, end REAL, at REAL, side TEXT, prob REAL, quote REAL, avg REAL, qty REAL, cost REAL, fee REAL, outcome TEXT, pnl REAL, detail TEXT, PRIMARY KEY(session,slug))'); j.db.execute('INSERT INTO trades SELECT * FROM old'); j.db.execute('DROP TABLE old'); j.db.commit(); j.db.close()
   j=Journal(path); self.assertTrue(j.enter(sid,m,'DOWN',.6,.4,f,20,{},allow_repeat=True)); self.assertFalse(j.enter(sid,m,'DOWN',.6,.4,f,21,{},allow_repeat=True)); j.settle('btc','DOWN'); j.settle('btc','DOWN'); self.assertEqual([r['outcome'] for r in j.rows('SELECT * FROM trades ORDER BY at')],['SOLD','DOWN']); self.assertAlmostEqual(j.session()['cash'],1000-2*f['total']+sale['net']+f['qty']); j.db.close()
 def test_speculative(self):
  b=Book(); b.asks={.02:1000}; m={'end':2200,'minutes':60,'target':100}; sides=[(.01,'UP',.04,b)]; self.assertIsNotNone(speculative_candidate(m,sides,[(990,98),(995,98.1),(1000,98.2)],1000)); self.assertIsNone(speculative_candidate(m,sides,[(990,98.2),(995,98.1),(1000,98)],1000))
 def test_one_sided(self):
  b=Book(); b.valid=True; b.ts=time.time(); b.bids={.95:100}; self.assertTrue(b.sellable(time.time())); self.assertFalse(b.fresh(time.time())); self.assertFalse(b.sellable(time.time()+5))
