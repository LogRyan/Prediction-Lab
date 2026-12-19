"""Matched paper-only entry experiments; isolated from primary wallet.
All threshold variants use the same target sizing and settlement policy.
"""
POLICIES={'Edge 1pp / hold':(.01,False),'Edge 3pp / hold':(.03,False),
          'Edge 5pp / hold':(.05,False),'Edge 1pp / managed':(.01,True),'Edge 1pp / value':(.01,True),'Edge 1pp / adaptive value':(.01,True)}

def enter(e,m,sides,now,fee_fn,spot,name):
    from engine import edge_fill,entry_profitability,DEFAULT
    import json
    threshold,_=POLICIES[name]
    if not m.get('target') or not spot or not 0<=now-spot[-1][0]<=3 or not e.running: return
    if now-m['start']<{5:15,15:30,60:60}[m['minutes']]:return
    candidates=[x for x in sides if x[0]>=threshold and x[3].fresh(now)
                and 0<x[3].ask<1 and x[3].ask-x[3].bid<=.035
                and 1/(x[3].ask+fee_fn(x[3].ask,m['fee']))-1>=.10]
    if not candidates:return
    _,side,p,b=max(candidates,key=lambda x:x[0])
    realized,exposure,opened=e.j.db.execute(
        'SELECT coalesce(sum(pnl),0),coalesce(sum(CASE WHEN pnl IS NULL THEN cost ELSE 0 END),0),count(CASE WHEN pnl IS NULL THEN 1 END) FROM research_trades WHERE session=? AND strategy=?',(e.s,name)).fetchone()
    equity=1000+realized; cash=equity-exposure
    if opened>=12 or cash<=0:return
    budget=min(cash*.02,cash*.08,max(0,equity*.18-exposure))
    fill=edge_fill(b.asks,budget,m['fee'],min(.99,b.ask+.01),p,threshold)
    if fill['qty']<max(1,m['minsize']) or fill['total']<DEFAULT['minimum'] or entry_profitability(fill,DEFAULT):return
    e.j.db.execute('INSERT OR IGNORE INTO research_trades(session,strategy,slug,side,at,end,qty,cost,detail) VALUES(?,?,?,?,?,?,?,?,?)',
                   (e.s,name,m['slug'],side,now,m['end'],fill['qty'],fill['total'],json.dumps(
                       {'prob':p,'quote':b.ask,'version':'5.3','edge_threshold':threshold,
                        'expected_edge':p-fill['total']/fill['qty'],'fill':fill,'entry_type':'shadow'})))
