import tempfile, unittest, time
from pathlib import Path
from engine import Journal, Engine, DEFAULT
class Performance(unittest.TestCase):
 def test_large_history_migration_and_publish(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'db'; j=Journal(path); sid=j.session()['id']; now=time.time()
   with j.db:
    j.db.executemany('INSERT INTO prediction_history VALUES(?,?,?,?,?,?,?,?)',((sid,'market'+str(i//120),'BTC',5,now-10,now-20,'SAMPLE','{}') for i in range(34560)))
    j.db.execute("DELETE FROM migrations WHERE name='history_market_index'")
   j.db.close(); j=Journal(path)
   self.assertEqual(j.db.execute('SELECT count(*) FROM history_markets').fetchone()[0],288)
   j.settle('market0','UP'); j.settle('market0','UP')
   self.assertEqual(j.db.execute("SELECT count(*) FROM prediction_history WHERE event='SETTLED'").fetchone()[0],1)
   e=Engine(path); e.j=j;e.s=sid;e.cfg=DEFAULT.copy();e.evaluate();e.publish()
   self.assertEqual(j.db.execute("SELECT count(*) FROM prediction_history WHERE event='SAMPLE'").fetchone()[0],34560)
   self.assertEqual(j.db.execute("SELECT count(*) FROM prediction_history WHERE event='EXPIRED'").fetchone()[0],287)
   j.db.close()
