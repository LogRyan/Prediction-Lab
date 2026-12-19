import unittest,tempfile
from pathlib import Path
from engine import Journal,simulate_fill,simulate_sale
class Lots(unittest.TestCase):
 def test_multiple_partial_settlement(self):
  with tempfile.TemporaryDirectory() as d:
   j=Journal(Path(d)/'db'); sid=j.session()['id']; m={'slug':'x','asset':'BTC','minutes':5,'end':300}; f=simulate_fill({.4:100},5,.05)
   for side in ('UP','UP','DOWN'): self.assertTrue(j.enter(sid,m,side,.6,.4,f,1,{},allow_multiple=True))
   rows=j.rows('SELECT rowid AS trade_id,* FROM trades'); t=rows[0]; sale=simulate_sale({.7:100},t['qty']/2,.05)
   self.assertTrue(j.sell(sid,'x',sale,2,'Manual user override',trade_id=t['trade_id'])); self.assertEqual(len(j.rows('SELECT * FROM trades WHERE outcome IS NULL')),3)
   j.settle('x','UP'); j.settle('x','UP'); self.assertAlmostEqual(j.session()['cash'],1000-3*f['total']+sale['net']+1.5*f['qty']); j.db.close()
