"""Independent persistent paper wallets, sharing the live market feed."""
import json, shadow, adaptive
NAMES=('Control','Patient','Aggressive','Reversal','Adaptive','Settlement')+tuple(shadow.POLICIES)
SCHEMA='''CREATE TABLE IF NOT EXISTS research_trades(id INTEGER PRIMARY KEY,session INTEGER,strategy TEXT,slug TEXT,side TEXT,at REAL,end REAL,qty REAL,cost REAL,exit_at REAL,pnl REAL,reason TEXT,peak REAL DEFAULT 0,post_peak REAL,settlement REAL,detail TEXT); CREATE INDEX IF NOT EXISTS research_active ON research_trades(session,slug) WHERE pnl IS NULL; CREATE INDEX IF NOT EXISTS research_group ON research_trades(session,strategy); CREATE UNIQUE INDEX IF NOT EXISTS research_once ON research_trades(session,strategy,slug);'''
def phase_exit(roi,left,duration,spot,change,prob):
    phase=left/duration
    if phase>.6: return None
    if phase>.2:
        return 'Confirmed adverse trend' if roi<=-.55 and spot<-.35 and change<-.04 else None
    return 'Late adverse outlook' if roi<=-.15 and spot<-.15 and (prob is not None and prob<.35) else None

def step(e,m,sides,now,fill_fn,sale_fn,fee_fn,exit_fn,spot):
    db=e.j.db; sid=e.s; left=m['end']-now; duration=m['minutes']*60
    if not m['accept'] or left<=2:return
    with db:
        rows=e.j.rows('SELECT * FROM research_trades WHERE session=? AND slug=?',(sid,m['slug']))
        by={r['strategy']:r for r in rows}
        for name in NAMES:
            r=by.get(name)
            if r:
                _,_,p,b=next(x for x in sides if x[1]==r['side']); sale=sale_fn(b.bids,r['qty'],m['fee'])
                if not sale['complete']:continue
                gain=sale['net']-r['cost']; peak=max(r['peak'],gain); roi=gain/r['cost']; signal,change=exit_fn(spot,e.hist[m['slug']],r['side'],now)
                if r['pnl'] is not None:
                    if r['post_peak'] is None or gain>r['post_peak']:db.execute('UPDATE research_trades SET post_peak=max(coalesce(post_peak,?),?) WHERE id=?',(gain,gain,r['id']))
                    continue
                reason=None
                if name=='Adaptive' or (name in shadow.POLICIES and shadow.POLICIES[name][1]):
                    from engine import managed_exit
                    position=dict(r,minutes=m['minutes'],detail=r['detail'] or '{}')
                    reason=managed_exit(position,sale,r['cost'],p,0,peak,signal,change,now,value_aware=name in ('Edge 1pp / value','Edge 1pp / adaptive value'))
                    if name=='Edge 1pp / adaptive value' and m.get('target') and spot and 0<=now-spot[-1][0]<=3:
                        up=next(x[3] for x in sides if x[1]=='UP'); down=next(x[3] for x in sides if x[1]=='DOWN')
                        base=((up.bid+up.ask)/2+1-(down.bid+down.ask)/2)/2
                        reason,_=adaptive.exit_value(position,sale,r['cost'],p,base if r['side']=='UP' else 1-base,peak,signal,change,now,reason)
                elif name!='Settlement' and name not in shadow.POLICIES:
                    if roi>=.60:reason='60% ROI'
                    elif name=='Control' and roi<=-.30:reason='30% loss'
                    elif peak>=.20*r['cost'] and gain<=.8*peak:reason='Trailing profit'
                    elif name!='Reversal':reason=phase_exit(roi,left,duration,signal,change,p)
                if peak>r['peak']:db.execute('UPDATE research_trades SET peak=? WHERE id=?',(peak,r['id']))
                if reason:db.execute('UPDATE research_trades SET pnl=?,exit_at=?,reason=? WHERE id=?',(gain,now,reason,r['id']))
                continue
            if name in shadow.POLICIES:
                shadow.enter(e,m,sides,now,fee_fn,spot,name); continue
            if not e.running or now-m['start']<15:continue
            candidates=[]
            for edge,side,p,b in sides:
                signal,change=exit_fn(spot,e.hist[m['slug']],side,now)
                if name=='Reversal':
                    if b.ask<=.10 and left/duration>.35 and signal>.15 and change>=0:candidates.append((signal,side,p,b))
                elif edge>.015 and (name!='Adaptive' or signal>.1 and m.get('target')):candidates.append((edge,side,p,b))
            if not candidates:continue
            _,side,p,b=max(candidates,key=lambda x:x[0]); totals=db.execute('SELECT coalesce(sum(pnl),0),coalesce(sum(CASE WHEN pnl IS NULL THEN cost ELSE 0 END),0) FROM research_trades WHERE session=? AND strategy=?',(sid,name)).fetchone(); equity=1000+totals[0]; cash=equity-totals[1]
            price=b.ask+fee_fn(b.ask,m['fee']); k=max(0,(p-price)/max(.01,1-price)); frac=(.002+.003*min(1,k)) if name=='Reversal' else min(.08,.003+(.077 if name=='Aggressive' else .037)*k)
            budget=min(cash*frac,cash,max(0,equity*.18-totals[1]))
            if name=='Adaptive':
                from engine import sized_budget
                budget=sized_budget(cash,equity,totals[1],p,price)
            fill=fill_fn(b.asks,budget,m['fee'],b.ask+.02)
            if fill['total']<1 or fill['qty']<max(1,m['minsize']):continue
            if name!='Reversal' and p<=fill['total']/fill['qty']:continue
            if name=='Adaptive':
                from engine import entry_profitability,DEFAULT
                if fill['total']<DEFAULT['minimum'] or entry_profitability(fill,DEFAULT):continue
            db.execute('INSERT INTO research_trades(session,strategy,slug,side,at,end,qty,cost,detail) VALUES(?,?,?,?,?,?,?,?,?)',(sid,name,m['slug'],side,now,m['end'],fill['qty'],fill['total'],json.dumps({'prob':p,'quote':b.ask,'version':'4.19','context':e.context(m['asset'],now)})))
def settle(db,slug,outcome,now):
    db.execute('UPDATE research_trades SET settlement=CASE WHEN side=? THEN qty-cost ELSE -cost END WHERE slug=?',(outcome,slug));db.execute("UPDATE research_trades SET pnl=settlement,exit_at=?,reason='Settlement' WHERE slug=? AND pnl IS NULL",(now,slug))
def stats(db,sid):
    rows=db.execute('SELECT strategy,count(*),sum(pnl IS NOT NULL),sum(pnl>0),coalesce(sum(pnl),0),coalesce(sum(CASE WHEN pnl IS NULL THEN cost ELSE 0 END),0) FROM research_trades WHERE session=? GROUP BY strategy',(sid,)).fetchall(); by={r[0]:list(r) for r in rows};return [by.get(n,[n,0,0,0,0,0]) for n in NAMES]

def diagnostics(db,sid):
    rows=db.execute("SELECT strategy, sum(CASE WHEN pnl>0 THEN pnl ELSE 0 END), -sum(CASE WHEN pnl<0 THEN pnl ELSE 0 END), avg(CASE WHEN pnl IS NOT NULL THEN pnl/nullif(cost,0) END), avg(exit_at-at), avg(CASE WHEN post_peak IS NOT NULL AND pnl IS NOT NULL THEN max(0,post_peak-pnl) END) FROM research_trades WHERE session=? GROUP BY strategy",(sid,))
    return {n:dict(profit_factor=w/l if l else None,roi=roi,hold=hold,missed=missed) for n,w,l,roi,hold,missed in rows}
