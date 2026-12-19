"""Offline regression tests for prediction continuity and quote recovery."""
import asyncio, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from engine import Engine, Journal, DEFAULT, Book

def make_book(now,bid=.45,ask=.48):
    b=Book(); b.valid=True; b.ts=now
    b.bids={} if bid is None else {bid:100}
    b.asks={} if ask is None else {ask:100}
    return b

def fixture(now,slug='market'):
    return dict(slug=slug,asset='BTC',minutes=5,end=now+120,start=now-180,tokens={'UP':'u','DOWN':'d'},fee=.05,minsize=1,accept=True,target=100,title='Fixture',source='fixture')

class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.e=Engine(Path(self.temp.name)/'db');self.e.j=Journal(self.e.path);self.e.s=self.e.j.session()['id'];self.e.cfg=DEFAULT.copy()
        self.now=int(time.time());self.m=fixture(self.now);self.e.markets[('BTC',5)]=self.m
    def tearDown(self):
        self.e.j.db.close();self.temp.cleanup()
    def evaluate(self):
        self.e.evaluate();return self.e.views[0]
    def test_live_partial_last_known_recovered(self):
        e=self.e;now=self.now
        e.books={'u':make_book(now),'d':make_book(now,.51,.54)}
        live=self.evaluate();self.assertEqual(live['forecast_status'],'live')
        self.assertEqual(live['display_prob'],live['prob'])
        e.books['d'].ts=now-20
        partial=self.evaluate();self.assertEqual(partial['forecast_status'],'partial')
        self.assertIsNone(partial['prob']);self.assertIsNone(partial['edge'])
        e.books['u'].ts=now-20
        saved=self.evaluate();self.assertEqual(saved['forecast_status'],'last_known')
        self.assertEqual(saved['display_prob'],partial['display_prob'])
        self.assertEqual(saved['forecast_at'],partial['forecast_at'])
        self.assertEqual(self.evaluate()['forecast_at'],saved['forecast_at'])
        e.books={'u':make_book(now),'d':make_book(now,.51,.54)}
        self.assertEqual(self.evaluate()['forecast_status'],'live')
    def test_spot_only_updates_with_no_executable_books(self):
        e=self.e;now=self.now;e.running=True
        e.spot['BTC'].extend((now-i,100) for i in range(120,-1,-1))
        v1=self.evaluate();self.assertEqual(v1['forecast_source'],'Spot proxy only')
        e.spot['BTC'][-1]=(now,101)
        v2=self.evaluate();self.assertGreater(v2['display_prob'],v1['display_prob'])
        self.assertIsNone(v2['prob']);self.assertIsNone(v2['edge']);self.assertEqual(e.pending,{})
        self.assertEqual(e.j.rows('SELECT * FROM trades'),[])
        self.assertEqual(e.j.rows('SELECT * FROM predictions'),[])
    def test_new_market_does_not_inherit_old_prediction(self):
        e=self.e;now=self.now;e.books={'u':make_book(now),'d':make_book(now,.51,.54)}
        self.evaluate();e.books={};e.markets[('BTC',5)]=fixture(now,'next')
        view=self.evaluate();self.assertEqual(view['forecast_status'],'unavailable')
        self.assertIsNone(view['display_prob']);self.assertNotIn('market',e.forecast_cache)
    def test_one_sided_book_does_not_become_executable_forecast(self):
        e=self.e;now=self.now;e.books={'u':make_book(now,bid=None),'d':make_book(now,.51,.54)}
        v=self.evaluate();self.assertEqual(v['forecast_status'],'partial')
        self.assertIsNone(v['prob']);self.assertIsNone(v['edge'])
    def test_independent_rest_recovery_one_sided(self):
        e=self.e;now=self.now;e.books={'u':make_book(now,bid=None)}
        async def fake_fetch(url,params):
            if params['token_id']=='d':await asyncio.sleep(30)
            return dict(asset_id='u',timestamp=str(time.time()),bids=[dict(price='.45',size='100')],asks=[dict(price='.48',size='100')])
        async def scenario():
            with patch('engine.fetch',fake_fetch):
                task=asyncio.create_task(e.book_recovery())
                try:
                    for _ in range(15):
                        if e.books['u'].fresh(time.time()):break
                        await asyncio.sleep(.05)
                    self.assertTrue(e.books['u'].fresh(time.time()))
                    self.assertEqual(e.books['u'].source,'REST')
                    self.assertNotIn('d',e.books)
                finally:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
        asyncio.run(scenario())
if __name__=='__main__':unittest.main()
