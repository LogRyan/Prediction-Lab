"""Chronological, snapshot-resolution paper replay using shared 5.3 primitives.
No future outcome is used before its recorded settlement event. Not exchange fill replay.
"""
import csv, json, itertools, sqlite3, math, sys
from pathlib import Path
import adaptive, policy
from engine import (Journal, DEFAULT, fixed_config, Book, fee_per_share, simulate_fill, edge_fill,
                    simulate_sale, paper_allocation, entry_profitability, entry_guard, managed_exit, exit_momentum)

def num(x):
    try:
        v=float(x);return v if math.isfinite(v) else None
    except (TypeError,ValueError):return None

def csv_rows(path,session):
    with open(path,encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            if int(row['session'])!=int(session):continue
            event=row['event']; d={}
            if event=='SETTLED':d['outcome']=row.get('data_outcome')
            if event=='SAMPLE':
                for k in ('prob','baseline','fee','target','minsize','up_age','down_age'):
                    d[k]=num(row.get('data_'+k))
                for k in ('running','books_fresh','accept'):
                    d[k]=row.get('data_'+k)=='True'
                depth={}
                for side in ('UP','DOWN'):
                    try:depth[side]={x:json.loads(row['data_depth_'+side+'_'+x]) for x in ('bids','asks')}
                    except (KeyError,ValueError):depth={};break
                d['depth']=depth
                a=row['asset']; prefix='data_context_signals_'+a+'_'
                d['context']={'signals':{a:{'price':num(row.get(prefix+'price')),'age':num(row.get(prefix+'age')),'returns':{str(x):num(row.get(prefix+'returns_'+str(x))) for x in (5,15,30)}}}}
            yield dict(slug=row['slug'],asset=row['asset'],minutes=int(row['minutes']),end=float(row['end']),at=float(row['at']),event=event,payload=d)

def sqlite_rows(path,session):
    p=Path(path).resolve()
    db=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA query_only=ON')
        for r in db.execute('SELECT slug,asset,minutes,end,at,event,payload FROM prediction_history WHERE session=? ORDER BY at,rowid',(session,)):
            row=dict(r);row['payload']=json.loads(row['payload']);yield row
    finally:db.close()

def snapshot(row):
    d=row['payload']; at=row['at']
    if not d.get('depth') or not d.get('books_fresh') or d.get('fee') is None or d.get('prob') is None or d.get('baseline') is None:return None
    if not (0<=d['prob']<=1 and 0<=d['baseline']<=1 and 0<=d['fee']<=1):return None
    books={}
    for side in ('UP','DOWN'):
        try:
            b=Book();b.valid=True
            age=d.get(side.lower()+'_age')
            if age is None: return None
            b.ts=at-age;b.bids={float(p):float(q) for p,q in d['depth'][side]['bids'] if 0<float(p)<1 and float(q)>0};b.asks={float(p):float(q) for p,q in d['depth'][side]['asks'] if 0<float(p)<1 and float(q)>0}
            if not b.fresh(at):return None
            books[side]=b
        except (KeyError,TypeError,ValueError):return None
    return books

class Wallet:
    def __init__(self,name,initial):
        self.name=name;self.cfg=fixed_config({**DEFAULT,'wallet':initial,'paper_sizing':'Legacy adaptive','paper_policy':name})
        self.j=Journal(':memory:');self.sid=self.j.new(self.cfg)['id'];self.pending={};self.history={};self.last_marks={};self.peak=initial;self.maxdd=0.;self.initial=initial
        self.buy_count=0
    def lots(self):return self.j.rows('SELECT rowid AS trade_id,* FROM trades WHERE session=?',(self.sid,))
    def state(self):
        cash=self.j.rows('SELECT cash FROM sessions WHERE id=?',(self.sid,))[0]['cash']
        opened=[t for t in self.lots() if t['outcome'] is None]
        exposure=sum(t['cost']+t['fee'] for t in opened)
        equity=cash+sum(t['qty']*self.last_marks[t['slug'],t['side']] if (t['slug'],t['side']) in self.last_marks else t['cost'] for t in opened)
        return cash,opened,exposure,equity
    def frame(self,rows):
        candidates=[]
        for row in rows:
            at=row['at'];slug=row['slug'];d=row['payload']
            if row['event']=='SETTLED':
                self.j.settle(slug,d.get('outcome'));self.pending.pop(slug,None);continue
            if row['event']!='SAMPLE':continue
            books=snapshot(row)
            if not books or not d.get('running') or not d.get('accept',True) or row['end']-at<=2:
                self.pending.pop(slug,None);continue
            m=dict(slug=slug,asset=row['asset'],minutes=row['minutes'],end=row['end'],start=row['end']-row['minutes']*60,fee=d['fee'],minsize=d.get('minsize') or 1,target=d.get('target'))
            for side,b in books.items():self.last_marks[slug,side]=b.bid
            p=d['prob'];base=d['baseline']; sides=[(p-books['UP'].ask-fee_per_share(books['UP'].ask,m['fee']),'UP',p,base,books['UP']),(1-p-books['DOWN'].ask-fee_per_share(books['DOWN'].ask,m['fee']),'DOWN',1-p,1-base,books['DOWN'])]
            h=self.history.setdefault(slug,[]);h.append((at,base));h[:]=[(t,x) for t,x in h if t>=at-120]
            sig=d.get('context',{}).get('signals',{}).get(m['asset'],{});spot=[]
            if sig.get('price') and sig.get('age') is not None and 0<=sig['age']<=3:
                for seconds in (30,15,5):
                    ret=sig.get('returns',{}).get(str(seconds))
                    if ret is not None and ret>-1:spot.append((at-seconds,sig['price']/(1+ret)))
                spot.append((at-sig['age'],sig['price']))
            cash,opened,exposure,equity=self.state();sold=False
            for t in [t for t in opened if t['slug']==slug]:
                b=books[t['side']];hp=p if t['side']=='UP' else 1-p;bp=base if t['side']=='UP' else 1-base
                sale=simulate_sale(b.bids,t['qty'],m['fee']);cost=t['cost']+t['fee']
                peak=self.j.position_peak(t,sale['net']-cost) if sale['complete'] else 0
                signal,change=exit_momentum(spot,h,t['side'],at)
                reason=managed_exit(t,sale,cost,hp,0,peak,signal,change,at,value_aware=self.name!=policy.BASELINE)
                if self.name==policy.ADAPTIVE and m['target'] and spot:
                    reason,_=adaptive.exit_value(t,sale,cost,hp,bp,peak,signal,change,at,reason)
                elif self.name==policy.ADAPTIVE:
                    reason=managed_exit(t,sale,cost,None,0,peak,signal,change,at,False)
                if reason and self.j.sell(self.sid,slug,sale,at,reason,trade_id=t['trade_id']):sold=True;continue
                if not reason and (self.name!=policy.ADAPTIVE or sale['net']>=hp*t['qty']-.01*t['qty']) and sale['complete'] and sale['net']-cost>=.30*cost and signal>.20 and change>=0 and not json.loads(t['detail']).get('partial_taken'):
                    partial=simulate_sale(b.bids,t['qty']*.5,m['fee'])
                    if partial['complete'] and self.j.sell(self.sid,slug,partial,at,'Scale out: secure profit',trade_id=t['trade_id']):sold=True
            cash,opened,exposure,equity=self.state()
            if sold or any(t['slug']==slug for t in opened) or not m['target'] or not spot:
                self.pending.pop(slug,None);continue
            prior=[t for t in self.lots() if t['slug']==slug]
            closed=[(t,json.loads(t['detail'])) for t in prior if t['outcome']=='SOLD']
            # Same observed-entry restrictions used for all comparison policies.
            if not prior and at-m['start']<{5:15,15:30,60:60}.get(m['minutes'],60):continue
            eligible=[x for x in sides if x[0]>0 and 1/(x[4].ask+fee_per_share(x[4].ask,m['fee']))-1>=.10]
            if not eligible:self.pending.pop(slug,None);continue
            edge,side,prob,side_base,b=max(eligible,key=(lambda x:(adaptive.conservative_probability(x[2],x[3]) or 0)-x[4].ask-fee_per_share(x[4].ask,m['fee'])) if self.name==policy.ADAPTIVE else lambda x:.75*x[2]+.25*x[0]);price=b.ask+fee_per_share(b.ask,m['fee'])
            threshold=.01
            if closed:
                if self.name==policy.BASELINE:
                    if len(closed)>=4 or at-max(d.get('exit',{}).get('at',0) for _,d in closed)<15:self.pending.pop(slug,None);continue
                else:
                    reason,threshold=policy.reentry_gate(closed,side,prob,price,edge,at,m['minutes'])
                    if reason:self.pending.pop(slug,None);continue
            qprob=adaptive.conservative_probability(prob,side_base) if self.name==policy.ADAPTIVE else prob
            if qprob-price<threshold or entry_guard(m,side,prob,b,'replay',opened,exposure,equity,at):
                self.pending.pop(slug,None);continue
            pending=self.pending.get(slug)
            self.pending[slug]=(side,at,b.ask,prob)
            if not pending or pending[0]!=side or at-pending[1]>(max(30,m['minutes']*8)):
                continue
            if at-pending[1]<(2 if closed else 1) or b.ask>pending[2]+.02 or prob<pending[3]-.025:continue
            self.pending.pop(slug,None)
            score=adaptive.rank(prob,side_base,price,b.ask-b.bid,sum(q*x for x,q in b.asks.items() if x<=b.ask+.01),m['end']-at,m['minutes'],sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']),equity)
            candidates.append((score,m,at,side,prob,qprob,b,threshold,pending,bool(closed)))
        if self.name==policy.ADAPTIVE:candidates.sort(key=lambda x:(-x[0],x[1]['slug']))
        for score,m,at,side,prob,qprob,b,threshold,pending,reentry in candidates:
            cash,opened,exposure,equity=self.state()
            if entry_guard(m,side,prob,b,'replay',opened,exposure,equity,at):continue
            alloc=paper_allocation(cash,equity,exposure,qprob,b.ask+fee_per_share(b.ask,m['fee']),b.ask-b.bid,m['end']-at,m['minutes'],False,self.cfg,asset_exposure=sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']))
            if self.name==policy.ADAPTIVE:alloc['budget']*=adaptive.size_factor(score)
            maxprice=min(.99,b.ask+.01,pending[2]+.02)
            fill=edge_fill(b.asks,alloc['budget'],m['fee'],maxprice,qprob,threshold) if self.name==policy.ADAPTIVE else simulate_fill(b.asks,alloc['budget'],m['fee'],maxprice)
            if fill['qty']<max(1,m['minsize']) or fill['total']<self.cfg['minimum'] or entry_profitability(fill,self.cfg) or qprob-fill['total']/fill['qty']<threshold-1e-12:continue
            if self.j.enter(self.sid,m,side,prob,b.ask,fill,at,{'entry_type':'re-entry' if reentry else 'directional','policy':self.name,'expected_edge':qprob-fill['total']/fill['qty']},allow_repeat=True,allow_multiple=True):self.buy_count+=1
        _,_,_,equity=self.state();self.peak=max(self.peak,equity);self.maxdd=max(self.maxdd,self.peak-equity)
    def result(self):
        cash,opened,exposure,equity=self.state();lots=self.lots();closed=[t for t in lots if t['pnl'] is not None]
        return {'cash':cash,'realized':sum(t['pnl'] for t in closed),'entries':self.buy_count,'open':len(opened),'closed_lots':len(closed),
                'fees':sum(t['fee']+json.loads(t['detail']).get('exit',{}).get('fee',0) for t in lots),'approx_marked_equity':equity,'approx_max_drawdown':self.maxdd}

def run(rows,initial=10000):
    wallets=[Wallet(n,initial) for n in policy.POLICIES]; skipped=usable=0
    try:
        last=float('-inf')
        for at,frame in itertools.groupby(rows,key=lambda r:r['at']):
            if at<last:raise ValueError('Replay input must be chronological')
            last=at;frame=list(frame)
            for r in frame:
                if r['event']=='SAMPLE':
                    if snapshot(r) is None:skipped+=1
                    else:usable+=1
            for wallet in wallets:wallet.frame(frame)
        return {'mode':'Approximate snapshot replay; selected shared rules, recorded forecasts, no intraperiod tick reconstruction or guaranteed fills. Comparison uses observed snapshots, not live strategy parity.','skipped_samples':skipped,'usable_samples':usable,'strategies':{w.name:w.result() for w in wallets}}
    finally:
        for w in wallets:w.j.db.close()

def run_sqlite(path,session,initial=10000):return run(sqlite_rows(path,session),initial)
if __name__=='__main__':
    path=sys.argv[1];session=int(sys.argv[2]);initial=float(sys.argv[3]) if len(sys.argv)>3 else 10000
    print(json.dumps(run(csv_rows(path,session) if path.lower().endswith('.csv') else sqlite_rows(path,session),initial),indent=2))
