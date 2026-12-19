"""Read-only candidate validation and trade review. Never changes active policy."""
import json, math

def unique_forecasts(rows):
    valid={}
    for r in sorted(rows,key=lambda r:(r['at'],r['slug'])):
        if r['outcome'] not in ('UP','DOWN') or not r['at']<r['end']: continue
        if not all(isinstance(r[k],(float,int)) and math.isfinite(r[k]) and 0<=r[k]<=1 for k in ('prob','baseline')): continue
        valid.setdefault(r['slug'],r)
    return sorted(valid.values(),key=lambda r:(r['at'],r['slug']))

def score(rows,weight):
    return sum((r['baseline']+weight*(r['prob']-r['baseline'])-(r['outcome']=='UP'))**2 for r in rows)/len(rows)

def validate(rows,min_train=80,min_test=40):
    """Chronological fit/holdout with an embargo of unresolved train markets.
    One forecast per market, no fitting on validation. Candidate is a diagnostic,
    not proof of a trading edge or authorization to automatically deploy.
    """
    results=[]
    rows=unique_forecasts(rows)
    for minutes in (5,15,60):
        group=[r for r in rows if r['minutes']==minutes]
        split=int(len(group)*.7)
        test=group[split:]
        train=[r for r in group[:split] if test and r['end']<test[0]['at']]
        report={'minutes':minutes,'unique':len(group),'train':len(train),'test':len(test),
                'status':'Collecting data','weight':None,'candidate_brier':None,
                'current_brier':None,'market_brier':None}
        if len(train)>=min_train and len(test)>=min_test:
            weight=min((0.,.25,.5,.75,1.),key=lambda w:score(train,w))
            candidate=score(test,weight); current=score(test,1); market=score(test,0)
            report.update(weight=weight,candidate_brier=candidate,current_brier=current,market_brier=market,
                status='Shadow candidate only' if candidate<min(current,market)-.001 else 'No validated improvement')
        results.append(report)
    return results

def review_trade(t,official=None):
    d=json.loads(t['detail'] or '{}')
    cost=t['cost']+t['fee']; pnl=t['pnl']
    outcome=t['outcome'] if t['outcome'] in ('UP','DOWN') else official
    hold=(t['qty'] if t['side']==outcome else 0)-cost if outcome in ('UP','DOWN') else None
    exit_info=d.get('exit',{})
    close=exit_info.get('at') or d.get('settlement',{}).get('at')
    return {'trade_id':t['trade_id'],'market':t['asset']+' '+str(t['minutes'])+'m','side':t['side'],
        'entry_actor':'Manual' if d.get('entry_type')=='manual' else 'Bot',
        'exit_actor':exit_info.get('actor','settlement'),'entry':t['avg'],'cost':cost,
        'pnl':pnl,'roi':pnl/cost if cost else None,'hold_pnl':hold,
        'exit_vs_hold':pnl-hold if hold is not None else None,
        'correct':t['side']==outcome if outcome in ('UP','DOWN') else None,
        'holding_s':close-t['at'] if close is not None else None,
        'entry_probability':t['prob'],'entry_edge':d.get('expected_edge'),
        'original_entry_cost':d.get('original_entry_cost'),'requested_budget':d.get('budget',d.get('requested_amount')),
        'exit_reason':exit_info.get('reason','Settlement' if t['outcome']!='SOLD' else 'Unknown'),
        'partial':bool(d.get('partial'))}

def trade_reviews(db,session,limit=250):
    rows=db.execute('SELECT rowid AS trade_id,* FROM trades WHERE session=? AND outcome IS NOT NULL AND pnl IS NOT NULL ORDER BY at DESC,rowid DESC LIMIT ?',(session,limit))
    results=[]
    for row in rows:
        t=dict(row); official=None
        if t['outcome']=='SOLD':
            resolved=db.execute("SELECT payload FROM prediction_history WHERE session=? AND slug=? AND event='SETTLED' ORDER BY at DESC LIMIT 1",(session,t['slug'])).fetchone()
            if resolved: official=json.loads(resolved[0]).get('outcome')
            if official not in ('UP','DOWN'):
                found=db.execute("SELECT outcome FROM predictions WHERE slug=? AND outcome IN ('UP','DOWN') LIMIT 1",(t['slug'],)).fetchone()
                if found: official=found[0]
        results.append(review_trade(t,official))
    return results

def strategy_breakdown(db,session):
    """Descriptive diagnostics only; no promotion or threshold updates."""
    groups=[]
    for label,expression in (
        ('Entry', "coalesce(json_extract(detail,'$.entry_type'),'unknown')"),
        ('Edge', """CASE WHEN json_extract(detail,'$.expected_edge') IS NULL THEN 'Unknown'
              WHEN json_extract(detail,'$.expected_edge')<=.015 THEN '≤1.5 pp'
              WHEN json_extract(detail,'$.expected_edge')<=.03 THEN '1.5–3 pp'
              WHEN json_extract(detail,'$.expected_edge')<=.05 THEN '3–5 pp'
              ELSE '>5 pp' END"""),
        ('Exit', "coalesce(json_extract(detail,'$.exit.reason'),'Settlement')")):
        rows=db.execute(f"""SELECT {expression} AS category,count(*),sum(pnl>0),sum(cost+fee),sum(pnl),
          sum(CASE WHEN pnl>0 THEN pnl ELSE 0 END),-sum(CASE WHEN pnl<0 THEN pnl ELSE 0 END)
          FROM trades WHERE session=? AND pnl IS NOT NULL GROUP BY category""",(session,))
        for name,n,wins,cost,pnl,gain,loss in rows:
            groups.append(dict(group=label,name=name,n=n,wins=wins,cost=cost,pnl=pnl,roi=pnl/cost if cost else None,pf=gain/loss if loss else None))
    return groups

def opportunity_review(db,session,limit=5000):
    """Latest recorded non-entry snapshot per market/reason; resolved direction only.
    Never implies a skipped opportunity could have filled or had positive expected return.
    """
    rows=db.execute("""SELECT slug,payload FROM decision_audit WHERE session=? AND kind='DECISION'
                       ORDER BY at DESC,id DESC LIMIT ?""",(session,limit))
    records={}
    for slug,payload in rows:
        try:d=json.loads(payload)
        except (ValueError,TypeError):continue
        if not d.get('running') or d.get('action') not in ('SKIP','WAIT','HOLD'):continue
        reason=d.get('reason','Unknown')
        if reason.startswith('Books:'):reason='Books unavailable'
        key=(slug,reason)
        if key not in records:records[key]=d
    outcomes=dict(db.execute("""SELECT slug,json_extract(payload,'$.outcome') FROM prediction_history
                               WHERE session=? AND event='SETTLED'""",(session,)))
    result={}
    for (slug,reason),d in records.items():
        group=result.setdefault(reason,dict(reason=reason,markets=0,positive_edge=0,resolved=0,correct=0))
        group['markets']+=1
        edge=d.get('edge_per_share')
        if isinstance(edge,(int,float)) and edge>0:
            group['positive_edge']+=1
            if d.get('side') in ('UP','DOWN') and outcomes.get(slug) in ('UP','DOWN'):
                group['resolved']+=1;group['correct']+=int(d['side']==outcomes[slug])
    return sorted(result.values(),key=lambda r:(-r['markets'],r['reason']))

def usage(db,session):
    """Original purchase events; split closing lots never count as purchases."""
    purchases=[r[0] for r in db.execute("""SELECT json_extract(payload,'$.total') FROM prediction_history
                  WHERE session=? AND event='BUY' AND json_extract(payload,'$.total') IS NOT NULL""",(session,))]
    purchases.sort()
    n=len(purchases)
    return dict(buys=n,turnover=sum(purchases),median=(purchases[(n-1)//2]+purchases[n//2])/2 if n else None)

def market_profiles(rows):
    """Separate 12 market profiles, with chronological embargo and pooled prior.
    Candidate weights remain diagnostic and never auto-promote.
    """
    rows=unique_forecasts(rows); result=[]
    for asset in ('BTC','ETH','SOL','XRP'):
        for minutes in (5,15,60):
            group=[r for r in rows if r.get('asset')==asset and r['minutes']==minutes]
            split=int(len(group)*.7); test=group[split:]
            train=[r for r in group[:split] if test and r['end']<test[0]['at']]
            r={'asset':asset,'minutes':minutes,'n':len(group),'fit':len(train),'holdout':len(test),'candidate':None,'market':None,'model':None,'weight':None,'status':'Shared baseline / collecting'}
            if len(train)>=40 and len(test)>=20:
                # Shared prior toward the unchanged model, rather than fitting tiny groups.
                weight=min((0.,.25,.5,.75,1.),key=lambda w:score(train,w)+.005*(1-w)**2)
                c=score(test,weight);m=score(test,0);b=score(test,1)
                r.update(candidate=c,market=m,model=b,weight=weight,status='Shadow candidate only' if c<min(m,b)-.001 else 'No validated improvement')
            result.append(r)
    return result
