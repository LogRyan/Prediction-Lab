import unittest,sqlite3
import research
class Research(unittest.TestCase):
 def test_time(self):
  self.assertIsNone(research.phase_exit(-.7,200,300,-1,-1,.01))
  self.assertIsNone(research.phase_exit(-.5,100,300,-1,-1,.01))
  self.assertIsNotNone(research.phase_exit(-.6,100,300,-1,-1,.01))
 def test_settlement(self):
  db=sqlite3.connect(':memory:');db.executescript(research.SCHEMA)
  db.execute("INSERT INTO research_trades(session,strategy,slug,side,qty,cost) VALUES(1,'Reversal','x','UP',200,2)")
  research.settle(db,'x','UP',100); self.assertEqual(research.stats(db,1)[3][4],198)
