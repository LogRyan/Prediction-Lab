"""Performance regression tests: no GUI display or live APIs required."""
import asyncio, concurrent.futures, tempfile, time, unittest
from pathlib import Path
from engine import Engine,Journal,DEFAULT,simulate_fill,simulate_sale
import decision, performance
from rendering import RetainedCanvas

class FakeCanvas:
    def __init__(self):self.created=0;self.updates=0;self.moves=0;self.deleted=[];self.binds={}
    def create_text(self,*a,**k):self.created+=1;return self.created
    create_rectangle=create_line=create_text
    def itemconfigure(self,*a,**k):self.updates+=1
    def coords(self,*a):self.moves+=1
    def delete(self,key):self.deleted.append(key)
    def tag_raise(self,key):pass
    def tag_bind(self,t,e,cb):self.binds[(t,e)]=cb

class FastTests(unittest.TestCase):
    def test_retained_canvas(self):
        raw=FakeCanvas();c=RetainedCanvas(raw)
        def frame(text,x,extra=True):
            c.begin();c.group('card');c.create_rectangle(0,0,100,60,fill='black');c.create_text(x,10,text=text)
            if extra:c.create_line(0,0,1,1)
            c.end()
        frame('first',10);frame('first',10)
        self.assertEqual((raw.created,raw.updates,raw.moves),(3,0,0))
        frame('second',20,False)
        self.assertEqual((raw.created,raw.updates,raw.moves),(3,1,1))
        self.assertEqual(raw.deleted,[3])
    def test_callback_refresh_without_rebinding(self):
        raw=FakeCanvas();c=RetainedCanvas(raw);seen=[]
        c.tag_bind('buy','click',lambda e:seen.append('previous'))
        c.tag_bind('buy','click',lambda e:seen.append('current'))
        raw.binds[('buy','click')](None);self.assertEqual(seen,['current'])
    def test_prepared_spot_matches_direct(self):
        now=1000.;spot=[(now-i,100+i*.001) for i in range(120,-1,-1)]
        inputs=decision.spot_inputs(spot,now)
        for duration in [30,60,300]:
            m=dict(target=100,end=now+duration)
            self.assertEqual(decision.spot_probability(spot,m,now),decision.spot_probability(spot,m,now,inputs))
    def test_analytics_and_immediate_ledger_update(self):
        with tempfile.TemporaryDirectory() as d:
            e=Engine(Path(d)/'db');e.j=Journal(e.path);e.s=e.j.session()['id'];e.cfg=DEFAULT.copy()
            e.evaluate();e.publish();self.assertEqual(e.state['pnl'],0)
            m=dict(slug='x',asset='BTC',minutes=5,end=time.time()+90)
            f=simulate_fill({.5:100},5,.05)
            self.assertTrue(e.j.enter(e.s,m,'UP',.6,.5,f,time.time(),{}))
            e.publish();self.assertEqual(len(e.state['trades']),1)
            sale=simulate_sale({.6:100},f['qty'],.05)
            self.assertTrue(e.j.sell(e.s,'x',sale,time.time(),'Manual user override'))
            e.publish();self.assertAlmostEqual(e.state['pnl'],sale['net']-f['total'])
            reports=performance.collect(e.path,e.s)
            self.assertEqual(reports['settled'],1);self.assertEqual(reports['wins'],1)
            self.assertAlmostEqual(reports['perf_assets']['BTC']['pnl'],e.state['pnl'])
            e.j.db.close()
    def test_slow_stats_cannot_block_publish_or_leak_session(self):
        with tempfile.TemporaryDirectory() as d:
            e=Engine(Path(d)/'db');e.j=Journal(e.path);e.s=e.j.session()['id'];e.cfg=DEFAULT.copy()
            e.stats_executor=object();e.stats_future=concurrent.futures.Future()
            e.history_stats={'session_id':e.s+1,'settled':999,'stats_at':time.time()}
            e.evaluate();e.publish()
            self.assertEqual(e.state['settled'],0)
            self.assertFalse(e.stats_future.done());self.assertIsNone(e.state['stats_at'])
            e.j.db.close()
    def test_live_loop_offline_start_and_stop(self):
        with tempfile.TemporaryDirectory() as d:
            e=Engine(Path(d)/'db')
            async def idle():
                await asyncio.Event().wait()
            for name in ('discovery','market_feed','book_recovery','spot_feed','analytics','settlement','candle_history'):
                setattr(e,name,idle)
            async def run():
                task=asyncio.create_task(e.run())
                for _ in range(100):
                    if e.state.get('stats_at'):break
                    await asyncio.sleep(.02)
                self.assertTrue(e.state.get('stats_at'))
                self.assertFalse(e.state['running'])
                e.commands.put(('quit',None))
                await asyncio.wait_for(task,5)
                self.assertTrue(e.audit_shutdown_ok)
            asyncio.run(run())
if __name__=='__main__':unittest.main()
