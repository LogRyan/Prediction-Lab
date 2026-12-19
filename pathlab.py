"""Sampled bid-path research, independent of wallet and execution policy.

One observation window per market/phase/side, no tick history on disk.
Missing coverage censors the window, not an assumed failed target. All
reported probabilities describe observed quote changes, not fillability.
"""
import collections, math, statistics, json, bisect, random
import forward
HORIZONS={5:45,15:90,60:180}
PHASES=(75,50,25)
DELTAS=(.03,.05,.10,.20)
SCHEMA="""CREATE TABLE IF NOT EXISTS bid_path_windows(
 slug TEXT NOT NULL, asset TEXT NOT NULL, minutes INTEGER NOT NULL,
 end REAL NOT NULL, phase INTEGER NOT NULL, side TEXT NOT NULL,
 at REAL NOT NULL, completed REAL NOT NULL, status TEXT NOT NULL,
 payload TEXT NOT NULL, PRIMARY KEY(slug,phase,side));
 CREATE INDEX IF NOT EXISTS bid_path_end ON bid_path_windows(end DESC);"""
def finite(x):return isinstance(x,(int,float)) and math.isfinite(x)
def features(bid,prob,base):
    return {'price_band':0 if bid<.33 else 1 if bid<.67 else 2,
            'signal_band':1 if prob-base>=.02 else -1 if prob-base<=-.02 else 0}
def phase_at(minutes,left):
    percent=100*left/(minutes*60)
    return next((phase for phase in PHASES if phase-5<=percent<=phase),None)
def events(row):
    return [float(row['max_delta']>=d-1e-9) for d in DELTAS]+[float(row['min_delta']<=-.05+1e-9)]
class Recorder:
    def __init__(self,db):
        self.db=db;self.active={};self.done=set();self.next_tick=0.
    def tick(self,now,markets,views,books,prepared=None):
        if now<self.next_tick:return
        self.next_tick=now+1.
        by={m['slug']:m for m in markets if m['end']>now}
        vmap={v['slug']:v for v in views}
        self.done={k for k in self.done if k[0] in by}
        completed=[]
        for key,w in list(self.active.items()):
            m=by.get(key[0]);deadline=w['at']+w['horizon']; b=books.get(m['tokens'][key[2]]) if m else None
            # Never associate a new period's book or a late observation with the old path.
            if not m or m['end']!=w['end']:
                self.finish(key,w,now,'censored',completed);continue
            if now>deadline+2.5:
                self.finish(key,w,now,'censored',completed);continue
            if now>=deadline:
                status='complete' if deadline-w['last']<=2.5 and w['max_gap']<=2.5 and w['n']>=int(w['horizon']*.65) else 'censored'
                self.finish(key,w,now,status,completed);continue
            if not b or not b.sellable(now) or not finite(b.bid) or not 0<b.bid<1:
                continue
            delta=b.bid-w['bid']
            w['max_gap']=max(w['max_gap'],now-w['last']);w['last']=now;w['n']+=1
            w['max_delta']=max(w['max_delta'],delta);w['min_delta']=min(w['min_delta'],delta);w['last_delta']=delta
            for d in DELTAS:
                if delta>=d-1e-9:w['hits'].setdefault(str(d),round(now-w['at'],3))
        for slug,m in by.items():
            v=vmap.get(slug,{});left=m['end']-now; phase=phase_at(m['minutes'],left)
            if phase is None or left<=HORIZONS[m['minutes']]+5 or not m.get('target') or not v.get('spot') or v.get('forecast_status')!='live' or v.get('forecast_trace',{}).get('spot_proxy_probability') is None:continue
            p=v.get('prob');base=v.get('baseline')
            if not finite(p) or not finite(base):continue
            for side in ('UP','DOWN'):
                key=(slug,phase,side)
                if key in self.active or key in self.done:continue
                b=books.get(m['tokens'][side])
                if not b or not b.fresh(now) or not 0<b.bid<b.ask<1:continue
                # Reopening the app or switching wallets cannot duplicate an observation.
                if self.db.execute('SELECT 1 FROM bid_path_windows WHERE slug=? AND phase=? AND side=?',key).fetchone():
                    self.done.add(key);continue
                sp=p if side=='UP' else 1-p;sb=base if side=='UP' else 1-base
                sim=scenario(sp,sb,b.bid,b.ask,m.get('fee'),left,m['minutes'],(prepared or {}).get(m['asset']),m['target'],side,horizon_s=HORIZONS[m['minutes']])
                self.active[key]=dict(scenario_probs=([x['probability'] for x in sim['targets']]+[sim['down5']]) if sim else None,slug=slug,asset=m['asset'],minutes=m['minutes'],end=m['end'],phase=phase,side=side,at=now,horizon=HORIZONS[m['minutes']],
                    bid=b.bid,ask=b.ask,prob=sp,base=sb,**features(b.bid,sp,sb),last=now,n=1,max_gap=0.,max_delta=0.,min_delta=0.,last_delta=0.,hits={})
        if completed:
            with self.db:
                self.db.executemany('INSERT OR IGNORE INTO bid_path_windows VALUES(?,?,?,?,?,?,?,?,?,?)',completed)
    def finish(self,key,w,now,status,completed):
        self.active.pop(key,None);self.done.add(key)
        # Even a confirmed hit is excluded from fit if the remaining path is censored.
        d={k:w[k] for k in ('horizon','bid','ask','prob','base','price_band','signal_band','n','max_gap','max_delta','min_delta','last_delta','hits','scenario_probs')}
        completed.append((w['slug'],w['asset'],w['minutes'],w['end'],w['phase'],w['side'],w['at'],now,status,json.dumps(d,separators=(',',':'))))
def load(db,limit=36000):
    rows=[]
    for r in db.execute("SELECT slug,asset,minutes,end,phase,side,at,completed,status,payload FROM bid_path_windows ORDER BY end DESC LIMIT ?",(limit,)):
        keys=('slug','asset','minutes','end','phase','side','at','completed','status')
        d=dict(zip(keys,r[:9]));d.update(json.loads(r[9]));rows.append(d)
    return rows
def model(rows):
    """Phase baseline; conditional price/signal buckets shrink to phase prior."""
    counts=collections.defaultdict(int);sums=collections.defaultdict(lambda:[0.]*5)
    for r in rows:
        for k in ((r['phase'],),(r['phase'],r['price_band'],r['signal_band'])):
            counts[k]+=1
            vals=events(r)
            for i,x in enumerate(vals):sums[k][i]+=x
    return {k:(counts[k],sums[k]) for k in counts}
def rates(m,phase,price_band,signal_band):
    n,s=m.get((phase,),(0,[0]*5))
    if n==0:return None
    prior=[(x+1)/(n+2) for x in s]
    k=(phase,price_band,signal_band);count,values=m.get(k,(0,[0]*5))
    pred=[(x+20*p)/(count+20) for x,p in zip(values,prior)]
    return prior,pred,count,n
def bounded(values,bid):
    return [v if bid+d<1 else 0. for v,d in zip(values,DELTAS)]+[values[4] if bid>.05 else 0.]
def distributions(rows):
    groups=collections.defaultdict(list)
    for r in rows:
        groups[(r['phase'],)].append(r)
        groups[(r['phase'],r['price_band'],r['signal_band'])].append(r)
    out={}
    for key,rs in groups.items():
        med=[]
        for d in DELTAS:
            times=[r['hits'][str(d)] for r in rs if str(d) in r['hits']]
            med.append(statistics.median(times) if times else None)
        out[key]={'maxima':sorted(r['max_delta'] for r in rs),'median_hit_s':med,'median_peak_delta':statistics.median(r['max_delta'] for r in rs),'median_low_delta':statistics.median(r['min_delta'] for r in rs)}
    return out
def fit_group(rows,minutes):
    # Group by independent market, not by the two related contract sides.
    ends={r['slug']:r['end'] for r in rows}
    keys=sorted(ends,key=lambda k:(ends[k],k))
    split=int(len(keys)*.7);hold=keys[split:];first=min((ends[k]-minutes*60 for k in hold),default=float('inf'))
    fit={k for k in keys[:split] if ends[k]<=first};hold=set(hold)
    a=[r for r in rows if r['slug'] in fit];b=[r for r in rows if r['slug'] in hold]
    m=model(a);scores=[];base_scores=[];scenario_scores=collections.defaultdict(list)
    # Equal weighting by market to limit correlated sides/phase inflation.
    per_market=collections.defaultdict(list)
    for r in b:
        if r.get('scenario_probs') is not None:
            scenario_scores[r['slug']].append([(x-z)**2 for x,z in zip(r['scenario_probs'],events(r))])
        rr=rates(m,r['phase'],r['price_band'],r['signal_band'])
        if rr is None:continue
        prior,pred,_,_=rr;y=events(r)
        prior,pred=bounded(prior,r.get('bid',.5)),bounded(pred,r.get('bid',.5))
        per_market[r['slug']].append(([(x-z)**2 for x,z in zip(pred,y)],[(x-z)**2 for x,z in zip(prior,y)]))
    for obs in per_market.values():
        scores.append([statistics.mean(x[0][i] for x in obs) for i in range(5)])
        base_scores.append([statistics.mean(x[1][i] for x in obs) for i in range(5)])
    cand=[statistics.mean(x[i] for x in scores) for i in range(5)] if scores else None
    ref=[statistics.mean(x[i] for x in base_scores) for i in range(5)] if scores else None
    sim=[statistics.mean(statistics.mean(x[i] for x in rs) for rs in scenario_scores.values()) for i in range(5)] if scenario_scores else None
    enough=len(fit)>=40 and len(scores)>=20
    improved=enough and cand[1]+.002<ref[1] and cand[4]<=ref[4]
    return {'fit':len(fit),'holdout':len(scores),'unique':len(keys),'candidate_brier':cand,'scenario_brier':sim,'scenario_markets':len(scenario_scores),'baseline_brier':ref,'assessment':'Holdout improvement (diagnostic)' if improved else 'No validated improvement' if enough else 'Collecting data','validated':bool(improved),'model':m,'distributions':distributions(a)}
def build(rows):
    groups=collections.defaultdict(list);censored=collections.Counter()
    for r in rows:
        if r['status']!='complete':censored[(r['asset'],r['minutes'])]+=1;continue
        for key in ((r['asset'],r['minutes']),('ALL',r['minutes'])):groups[key].append(r)
    result={}
    for key,items in groups.items():result[key]=fit_group(items,key[1])
    summary=[]
    for asset in ('BTC','ETH','SOL','XRP','ALL'):
        for minutes in HORIZONS:
            k=(asset,minutes);row=result.get(k,{})
            summary.append({'asset':asset,'minutes':minutes,'unique':row.get('unique',0),'fit':row.get('fit',0),'holdout':row.get('holdout',0),'candidate':row.get('candidate_brier'),'scenario':row.get('scenario_brier'),'scenario_markets':row.get('scenario_markets',0),'baseline':row.get('baseline_brier'),'assessment':row.get('assessment','Collecting data'),'censored':censored[k] if asset!='ALL' else sum(censored[(a,minutes)] for a in ('BTC','ETH','SOL','XRP'))})
    return result,summary
def estimate(models,asset,minutes,phase,bid,prob,base,needed_delta=None):
    if phase is None:return None
    f=features(bid,prob,base);candidate=None
    for key in ((asset,minutes),('ALL',minutes)):
        row=models.get(key)
        if not row:continue
        rr=rates(row['model'],phase,f['price_band'],f['signal_band'])
        if not rr:continue
        prior,pred,n,total=rr
        if total<20:continue
        selected=bounded(pred if row['validated'] and n>=12 else prior,bid)
        # Do not label fallback as validated conditional forecasts.
        status='Holdout-tested conditional' if row['validated'] and n>=12 else 'Descriptive phase baseline'
        group=(phase,f['price_band'],f['signal_band']) if status=='Holdout-tested conditional' else (phase,)
        dist=row['distributions'][group];maxima=dist['maxima'];med=dist['median_hit_s']
        recovery=None
        if needed_delta is not None and maxima:
            recovery=0. if bid+needed_delta>=1 else (len(maxima)-bisect.bisect_left(maxima,needed_delta-1e-9)+1)/(len(maxima)+2) if needed_delta>0 else 1.
        candidate={'source':key[0],'phase':phase,'horizon_s':HORIZONS[minutes],'fit_markets':row['fit'],'holdout_markets':row['holdout'],'bucket_windows':n,'phase_windows':total,'status':status,
                   'targets':[{'delta':d,'probability':selected[i] if bid+d<1 else 0.,'median_hit_s':med[i] if bid+d<1 else None} for i,d in enumerate(DELTAS)],'down5':selected[4] if bid>.05 else 0.,'median_peak_delta':min(1-bid,dist['median_peak_delta']),'median_low_delta':max(-bid,dist['median_low_delta']),
                   'recovery_delta':needed_delta,'recovery_probability':recovery,'recovery_is_descriptive':True}
        break
    return candidate
def current_phase(minutes,left):
    """Only show learned rates near the actual observation phase."""
    return phase_at(minutes,left)

# Fixed-seed antithetic path scenarios for continuous, explicitly unvalidated
# model probabilities. No randomness in a live decision cycle.
_rng=random.Random(541)
_half=[tuple(_rng.gauss(0,1) for _ in range(8)) for _ in range(32)]
SHOCKS=tuple(_half+[tuple(-x for x in path) for path in _half])
def scenario(prob,base,bid,ask,rate,left,minutes,inputs,target,side,needed_bid=None,horizon_s=None):
    """Discrete simulated paths on underlying spot; quote proxy, not a fill."""
    if not inputs or target is None or left<=2:return None
    initial=forward.plan(prob,base,bid,ask,rate,left,minutes,inputs,target,side)
    if initial is None:return None
    price,sigma,mean=inputs;sigma=max(.00012,sigma)
    horizon=initial['horizon_s'] if horizon_s is None else min(horizon_s,left-1);direction=1 if side=='UP' else -1
    z=direction*math.log(price/target)
    current=forward.cdf(z/math.sqrt(sigma*sigma*(left+30)+.0005**2))
    drift=direction*forward.clamp(mean,-sigma*.5,sigma*.5)*.35
    anchor=(bid+ask)/2+.5*(initial['settlement_probability']-base)
    haircut=max(.005,(ask-bid)/2)+.005
    step=horizon/8; scale=sigma*math.sqrt(step)
    times=[[] for _ in DELTAS];maxima=[];minima=[];recovered=0
    for shocks in SHOCKS:
        move=0.;high=bid;low=bid;first={}
        for i,q in enumerate(shocks,1):
            t=i*step;move+=q*scale
            proxy=forward.cdf((z+move+drift*min(t,30))/math.sqrt(sigma*sigma*(max(1,left-t)+30)+.0005**2))
            quote=forward.clamp(anchor+.65*(proxy-current)-haircut,.001,.999)
            high=max(high,quote);low=min(low,quote)
            for j,d in enumerate(DELTAS):
                if quote>=bid+d-1e-9 and j not in first:first[j]=t
        for j,t in first.items():times[j].append(t)
        maxima.append(high-bid);minima.append(low-bid)
        if needed_bid is not None and high>=needed_bid-1e-9:recovered+=1
    n=len(SHOCKS)
    return {'source':'Unvalidated spot-path scenarios','horizon_s':horizon,'n_paths':n,'steps':8,
            'targets':[{'delta':d,'probability':len(times[i])/n,'median_hit_s':statistics.median(times[i]) if times[i] else None} for i,d in enumerate(DELTAS)],
            'down5':sum(x<=-.05+1e-9 for x in minima)/n,'median_peak_delta':statistics.median(maxima),'median_low_delta':statistics.median(minima),
            'recovery_bid':needed_bid,'recovery_probability':recovered/n if needed_bid is not None else None}
def break_even_bid(cost_per_share,rate):
    """Bid needed to recover entry cost after modeled sale fee; None if impossible."""
    if not finite(cost_per_share) or not finite(rate) or not 0<=rate<=1 or cost_per_share>1:return None
    if cost_per_share<=0:return 0.
    lo,hi=0.,1.
    for _ in range(25):
        mid=(lo+hi)/2
        if mid-forward.fee(mid,rate)>=cost_per_share:hi=mid
        else:lo=mid
    return hi
