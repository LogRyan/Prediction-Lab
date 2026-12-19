import tempfile, time, statistics, math, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1] if len(sys.argv)>1 else str(Path(__file__).parent))
from engine import Engine,Journal,DEFAULT,ASSETS,DURATIONS,Book
with tempfile.TemporaryDirectory() as d:
 e=Engine(Path(d)/'bench.db');e.j=Journal(e.path);e.s=e.j.session()['id'];e.cfg=DEFAULT.copy()
 now=time.time()
 with e.j.db:
  e.j.db.executemany('INSERT INTO trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',[(e.s,'old'+str(i),'BTC',5,now-1000,now-1300,'UP',.6,.5,.5,10,5,.1,'UP',4.9,'{}') for i in range(20000)])
  e.j.db.executemany('INSERT INTO predictions VALUES(?,?,?,?,?,?,?,?,?,?)',[(e.s,'old'+str(i),'BTC',5,now-1000-i,now-1100-i,.6,.5,'synthetic','UP') for i in range(20000)])
 for a in ASSETS:
  e.spot[a].extend((now-i/20,100+math.sin(i/70)*.2) for i in range(9999,-1,-1))
  e.spot_minutes[a].extend((now-i*300,100+math.sin(i)*.25) for i in range(299,-1,-1))
  for n in DURATIONS:
   k=f'{a}-{n}';e.markets[(a,n)]={'slug':k,'asset':a,'minutes':n,'start':now-100,'end':now+200,'target':100,'tokens':{'UP':k+'u','DOWN':k+'d'},'fee':.05,'accept':True,'minsize':1}
   for t in (k+'u',k+'d'):
    b=Book();b.ts=now;b.valid=True;b.bids={.49:100};b.asks={.51:100};e.books[t]=b
   e.market_trades[k].extend(dict(at=now-i/50,usd=i%100+1,direction=1 if i%2 else -1,side='BUY',outcome='UP') for i in range(4999,-1,-1))
 e.evaluate();e.publish()
 vals=[]
 for _ in range(40):
  for b in e.books.values():b.ts=time.time()
  t=time.perf_counter();e.evaluate();e.publish();vals.append((time.perf_counter()-t)*1000)
 print('40 evaluate+publish loops; median %.1f ms, p95 %.1f ms, max %.1f ms'%(statistics.median(vals),sorted(vals)[37],max(vals)))
 e.j.db.close()
