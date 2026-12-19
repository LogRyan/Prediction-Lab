"""Measure fixed-horizon quote estimates against later sampled fresh bids.

One midpoint observation per market, both sides; target-hit *at review* not
first passage. 5.3 exports reconstruct inputs approximately; 5.4 uses saved
forecast plans. No assumed fills or P/L. All calculations are offline.
"""
import csv, math, json, sys, collections, statistics
from replay53 import num, sqlite_rows
import forward
def csv_data(path,session):
    with open(path,encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            if r['session']!=str(session) or r['event']!='SAMPLE':continue
            d={k:num(r.get('data_'+k)) for k in ('prob','baseline','fee','target','spot','up_bid','up_ask','down_bid','down_ask','up_age','down_age')}
            d['books_fresh']=r.get('data_books_fresh')=='True'
            d['features']={'sigma':num(r.get('data_features_sigma'))}
            prefix='data_context_signals_'+r['asset']+'_'
            d['context']={'signals':{r['asset']:{'price':num(r.get(prefix+'price')),'age':num(r.get(prefix+'age')),'returns':{'30':num(r.get(prefix+'returns_30'))}}}}
            # Export flattens plan fields; reconstruct compact exact numeric fields.
            plans={}
            for side in ('UP','DOWN'):
                pre='data_forward_plans_'+side+'_'
                vals={k:num(r.get(pre+k)) for k in ('horizon_s','expected_future_net','entry_cost_per_share')}
                if all(x is not None for x in vals.values()):plans[side]=vals
            d['forward_plans']=plans
            yield dict(slug=r['slug'],asset=r['asset'],minutes=int(r['minutes']),at=float(r['at']),end=float(r['end']),payload=d,event='SAMPLE')
def fresh(d):
    return d.get('books_fresh') and all(d.get(k) is not None for k in ('up_bid','down_bid','up_age','down_age','fee')) and all(-2<=d[k]<=4 for k in ('up_age','down_age'))
def plans(r):
    d=r['payload']
    if d.get('forward_plans'):return d['forward_plans'],True
    sig=d.get('context',{}).get('signals',{}).get(r['asset'],{})
    sigma=d.get('features',{}).get('sigma')
    ret=sig.get('returns',{}).get('30')
    price=sig.get('price')
    age=sig.get('age')
    if None in (sigma,ret,price,age,d.get('prob'),d.get('baseline')) or not 0<=age<=3 or ret<=-1:return {},False
    out={}
    for side in ('UP','DOWN'):
        p,b=d['prob'],d['baseline']
        if side=='DOWN':p,b=1-p,1-b
        out[side]=forward.plan(p,b,d.get(side.lower()+'_bid'),d.get(side.lower()+'_ask'),d.get('fee'),r['end']-r['at'],r['minutes'],(price,sigma,math.log1p(ret)/30),d.get('target'),side)
    return out,False
def validate(rows):
    markets=collections.defaultdict(list)
    for r in rows:
        if r['event']=='SAMPLE':markets[r['slug']].append(r)
    groups=collections.defaultdict(list)
    for rs in markets.values():
        rs.sort(key=lambda r:r['at']); half=rs[0]['end']-rs[0]['minutes']*30
        valid=[r for r in rs if fresh(r['payload']) and abs(r['at']-half)<=r['minutes']*15]
        if not valid:continue
        r=min(valid,key=lambda r:abs(r['at']-half));d=r['payload'];pp,exact=plans(r)
        for side,p in pp.items():
            if not p:continue
            horizon=r['at']+p['horizon_s']
            future=[x for x in rs if x['at']>=horizon and x['at']<r['end'] and x['at']-horizon<=max(35,r['minutes']*2) and fresh(x['payload'])]
            if not future:continue
            future=future[0]; bid=future['payload'][side.lower()+'_bid']
            actual=bid-forward.fee(bid,future['payload']['fee'])
            current=d[side.lower()+'_bid']; baseline=current-forward.fee(current,d['fee'])
            predicted=p['expected_future_net']
            groups[(r['minutes'],exact)].append((abs(predicted-actual),abs(baseline-actual),future['at']-horizon))
    return [{'minutes':key[0],'saved_exact_plan':key[1],'side_observations':len(v),'model_mae':statistics.mean(x[0] for x in v),'unchanged_bid_mae':statistics.mean(x[1] for x in v),'mean_observation_lag_s':statistics.mean(x[2] for x in v)} for key,v in sorted(groups.items())]
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('Usage: python forward_validate.py <history.csv|journal.sqlite3> <session>')
    path,session=sys.argv[1:]; rows=csv_data(path,session) if path.lower().endswith('.csv') else sqlite_rows(path,session)
    print(json.dumps(validate(rows),indent=2))
