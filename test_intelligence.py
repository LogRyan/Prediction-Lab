import unittest, intelligence, tempfile, sqlite3, replay
class Intelligence(unittest.TestCase):
 def test_causal(self):
  c=[(i,100+i*.01) for i in range(300)]; f=intelligence.features(c+[(999,99999)],[],299); self.assertEqual(f,intelligence.features(c,[],299)); self.assertEqual(f['regime'],'bullish'); self.assertEqual(f['rsi'],100)
 def test_empty(self):
  f=intelligence.features([],[],0); self.assertIsNone(f['target_z']); self.assertAlmostEqual(intelligence.adjust(.6,.5,f),.555)
 def test_replay_empty(self):
  with tempfile.TemporaryDirectory() as d:
   p=d+'/x.db'; db=sqlite3.connect(p);db.execute('CREATE TABLE prediction_history(session,slug,minutes,end,at,event,payload)');db.close(); self.assertEqual(replay.run(p,1)['strategies']['Control']['cash'],1000)
