"""Replay recorded observations through the live shadow-strategy engine."""
import sqlite3,json,sys,collections
from types import SimpleNamespace
from engine import simulate_fill,simulate_sale,fee_per_share,exit_momentum,Book
import research

def run(path,session):
    source=sqlite3.connect(path); db=sqlite3.connect(':memory:'); db.row_factory=sqlite3.Row; db.executescript(research.SCHEMA)
    journal=SimpleNamespace(db=db,rows=lambda q,args=():[dict(r) for r in db.execute(q,args)])
    e=SimpleNamespace(j=journal,s=session,running=False,hist=collections.defaultdict(lambda:collections.deque(maxlen=120)))
    skipped=0
    try:
        asset_column='asset' if any(r[1]=='asset' for r in source.execute('PRAGMA table_info(prediction_history)')) else "''"
        for slug,asset,minutes,end,at,event,payload in source.execute(f'SELECT slug,{asset_column},minutes,end,at,event,payload FROM prediction_history WHERE session=? ORDER BY at,rowid',(session,)):
            d=json.loads(payload)
            if event=='SETTLED':
                if d.get('outcome') in ('UP','DOWN'): research.settle(db,slug,d['outcome'],at)
                continue
            if event!='SAMPLE':continue
            if not d.get('depth') or not d.get('books_fresh') or d.get('fee') is None or d.get('prob') is None: skipped+=1;continue
            context=d.get('context') or {}; e.context=lambda asset,now:context
            signal=context.get('signals',{}).get(asset,{})
            spot=[]; price=signal.get('price'); age=signal.get('age')
            if price and age is not None and age<=5:
                for seconds in (30,15,5):
                    ret=signal.get('returns',{}).get(str(seconds))
                    if ret is not None and ret>-1:spot.append((at-seconds,price/(1+ret)))
                spot.append((at-age,price))
            e.hist[slug].append((at,d.get('baseline') if d.get('baseline') is not None else d['prob']))
            sides=[]
            for side,p in [('UP',d['prob']),('DOWN',1-d['prob'])]:
                b=Book(); b.bids=dict(d['depth'][side]['bids']); b.asks=dict(d['depth'][side]['asks'])
                if b.ask is None or b.bid is None:break
                sides.append((p-b.ask-fee_per_share(b.ask,d['fee']),side,p,b))
            if len(sides)!=2:skipped+=1;continue
            e.running=bool(d.get('running')); m={'slug':slug,'asset':asset,'minutes':minutes,'end':end,'start':end-minutes*60,'accept':d.get('accept',True),'fee':d['fee'],'minsize':d.get('minsize',1),'target':d.get('target')}
            research.step(e,m,sides,at,simulate_fill,simulate_sale,fee_per_share,exit_momentum,spot)
        return {'mode':'Shared live shadow strategy logic; approximate recorded depth, timing and spot history','skipped_samples':skipped,'strategies':{n:{'cash':1000+pnl-risk,'realized':pnl,'entries':entries,'open':entries-closed} for n,entries,closed,wins,pnl,risk in research.stats(db,session)}}
    finally:source.close();db.close()
if __name__=='__main__':print(json.dumps(run(sys.argv[1],int(sys.argv[2])),indent=2))
