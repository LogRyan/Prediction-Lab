import unittest,tempfile,json,sqlite3
from engine import Journal
import calibration,replay
class Updates(unittest.TestCase):
 def test_calibration(self):
  rows=[dict(minutes=5,prob=.9,baseline=.4,outcome='DOWN')]*100
  self.assertLess(calibration.weights(rows)[5],.5)
  self.assertEqual(calibration.weights(rows[:10]),{})
 def test_replay_settlement(self):
  with tempfile.TemporaryDirectory() as d:
   path=d+'/db';j=Journal(path);sid=j.session()['id'];m=dict(slug='x',asset='BTC',minutes=5,end=300)
   data=dict(depth={'UP':{'bids':[[.39,1000]],'asks':[[.4,1000]]},'DOWN':{'bids':[[.59,1000]],'asks':[[.6,1000]]}},books_fresh=True,fee=0,prob=.7,running=True)
   with j.db:
    j.history(sid,m,30,'SAMPLE',data);j.history(sid,m,301,'SETTLED',{'outcome':'UP'})
   j.db.close();r=replay.run(path,sid)['strategies']['Settlement'];self.assertEqual(r['entries'],1);self.assertGreater(r['realized'],0);self.assertEqual(r['open'],0)
