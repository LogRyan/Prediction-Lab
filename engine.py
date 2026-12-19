import calibration
"""Prediction Lab: public-data-only paper simulation. No order API or signing."""
import asyncio, collections, heapq, concurrent.futures, datetime as dt, json, math, os, queue, sqlite3, statistics, threading, time, urllib.parse, urllib.request
from pathlib import Path
import websockets
import research
import intelligence
import decision, audit, learning, performance, continuity, policy, telemetry, storage, adaptive, forward, pathlab

ASSETS = ('BTC','ETH','SOL','XRP')
DURATIONS = {5:'5m',15:'15m',60:'1h'}
GAMMA='https://gamma-api.polymarket.com/events/slug/'
DATA='https://data-api.polymarket.com/v2/'
CLOB_BOOK='https://clob.polymarket.com/book'
MARKET_WS='wss://ws-subscriptions-clob.polymarket.com/ws/market'
SPOT_WS='wss://ws-feed.exchange.coinbase.com'
DEFAULT={'wallet':1000.,'risk':8.0,'drawdown':15.,'stop':False,'assets':list(ASSETS),'durations':list(DURATIONS),'edge':5.,'delay':1000,'minimum':2.0,'min_roi':10.,'min_profit':.50,'take_profit':20.,'paper_sizing':'Target allocation','paper_target_pct':2.0,'paper_min_edge_pp':1.0,'paper_reentry_ms':2000,'paper_scale_in':False,'paper_policy':policy.BASELINE,'logging_profile':'Balanced','forward_min_pct':1.,'forward_exposure_pct':30.}

def stamp(s):
    try:
        v=float(s); return v/1000 if v>1e11 else v
    except (ValueError,TypeError): return dt.datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()

def unpack(x): return json.loads(x) if isinstance(x,str) else x

def get(url,params=None):
    if params: url+='?'+urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'PredictionLab/1.0','Accept':'application/json'}),timeout=8) as r: return json.load(r)

async def fetch(url,params=None): return await asyncio.to_thread(get,url,params)

def slug(asset,minutes,now): return f'{asset.lower()}-updown-{DURATIONS[minutes]}-{int(now)//(minutes*60)*(minutes*60)}'

def parse_event(e,asset,minutes):
    m=e['markets'][0]; outcomes=unpack(m['outcomes']); ids=unpack(m['clobTokenIds']); tokens={s.upper():str(t) for s,t in zip(outcomes,ids)}
    if set(tokens)!={'UP','DOWN'}: raise ValueError('Not an Up/Down market')
    fee=m.get('feeSchedule') or {}; target=(e.get('eventMetadata') or {}).get('priceToBeat')
    rate=float(fee['rate']) if m.get('feesEnabled') and 'rate' in fee and float(fee.get('exponent',1))==1 else (0. if m.get('feesEnabled') is False else None)
    return {'slug':m['slug'],'asset':asset,'minutes':minutes,'condition':m['conditionId'],'tokens':tokens,'start':stamp(m['eventStartTime']),'end':stamp(m['endDate']),'target':continuity.valid_target(target),'fee':rate,'accept':bool(m.get('acceptingOrders')) and not m.get('closed'),'source':m.get('resolutionSource') or e.get('resolutionSource',''),'minsize':float(m.get('orderMinSize') or 0),'title':m['question']}

def winner(e):
    m=e['markets'][0]; prices=list(map(float,unpack(m['outcomePrices']))); outcomes=unpack(m['outcomes'])
    if m.get('closed') and len(prices)==2 and sorted(prices)==[0.,1.]: return outcomes[prices.index(1.)].upper()
    return None

class Book:
    def __init__(self): self.bids={}; self.asks={}; self.ts=0.; self.seq=None; self.epoch=None; self.valid=False; self.source="WS"
    def snapshot(self,x,source="WS"):
        self.source=source
        self.bids={float(a['price']):float(a['size']) for a in x['bids'] if float(a['size'])>0}; self.asks={float(a['price']):float(a['size']) for a in x['asks'] if float(a['size'])>0}; self.ts=stamp(x['timestamp']); self.seq=int(x['seq']) if x.get('seq') is not None else None; self.epoch=x.get('epoch'); self.valid=True
    def update(self,x,t):
        if not self.valid: return False
        event_ts=stamp(t)
        n=int(x['seq']) if x.get('seq') is not None else None
        if self.seq is not None:
            if x.get('epoch')!=self.epoch or n is None or n>self.seq+1: self.valid=False; return False
            if n<=self.seq: return True
        if event_ts<self.ts: self.valid=False; return False
        side=self.bids if x['side']=='BUY' else self.asks; p=float(x['price']); q=float(x['size'])
        if q>0: side[p]=q
        else: side.pop(p,None)
        self.seq=n; self.epoch=x.get('epoch'); self.ts=event_ts
        # A mismatched best price indicates missing or out-of-order book updates.
        for key,value in [('best_bid',self.bid),('best_ask',self.ask)]:
            if x.get(key) is not None and value is not None and abs(float(x[key])-value)>1e-7: self.valid=False; return False
        return True
    @property
    def bid(self): return max(self.bids,default=None)
    @property
    def ask(self): return min(self.asks,default=None)
    def current(self,now): return self.valid and -2<=now-self.ts<=4 and (self.bid is None or self.ask is None or self.bid<self.ask)
    def sellable(self,now): return self.current(now) and self.bid is not None
    def fresh(self,now): return self.current(now) and self.bid is not None and self.ask is not None
    def imbalance(self):
        b=sum(self.bids[p] for p in sorted(self.bids,reverse=True)[:3]); a=sum(self.asks[p] for p in sorted(self.asks)[:3]); return (b-a)/(b+a) if a+b else 0

def fee_per_share(p,rate): return rate*p*(1-p)

def simulate_fill(asks,budget,rate,max_price=0.99):
    qty=cost=fees=0.; levels=[]
    for p,avail in sorted(asks.items()):
        if not 0<p<=max_price or avail<=0: continue
        f=fee_per_share(p,rate); q=min(avail,max(0.,budget-cost-fees)/(p+f)); q=math.floor(q*100)/100
        if q<=0: continue
        qty+=q; cost+=p*q; fees+=f*q; levels.append([p,q]);
        if budget-cost-fees<.01: break
    return {'qty':qty,'cost':cost,'fee':fees,'total':cost+fees,'avg':cost/qty if qty else 0.,'levels':levels}

# Conservative research strategy; no fitted parameters from the trade export.
STRATEGY='5.5 / probability research'
MIN_EDGE=.035
MAX_EXPOSURE=.18
MAX_POSITION=.08
CONFIRM_SECONDS=0.5

def flow_summary(rows,now,start):
    earliest=max(start,now-120); latest=now+1
    valid=[r for r in rows if earliest<=r['at']<=latest]
    ranked=heapq.nlargest(5,valid,key=lambda r:r['usd'])
    def pressure(items):
        total=sum(r['usd'] for r in items)
        return sum(r['usd']*r['direction'] for r in items)/total if total else 0.
    return {'count':len(valid),'volume':sum(r['usd'] for r in valid),'pressure':pressure(valid),'large_pressure':pressure(ranked[:5]),'largest':ranked[:5]}

from decision import forecast

def speculative_candidate(m,sides,spot,now):
    if m['end']-now < max(30,m['minutes']*60*.25): return None
    target=m.get('target')
    recent=[p for t,p in spot if now-30<=t<=now and p>0]
    if not target or len(recent)<3: return None
    for edge,side,prob,b in sides:
        direction=1 if side=='UP' else -1
        if .01<=prob<=.10 and b.ask<=.10 and direction*(recent[-1]-recent[0])>0 and edge>0:
            return edge,side,prob,b
    return None

def upside_allocation(roi):
    return 0 if roi<.10 else .25 if roi<.20 else .50 if roi<.40 else .75 if roi<.75 else 1.

def fixed_config(cfg):
    config={**DEFAULT}
    for key,lo,hi in (('wallet',1,1e9),('risk',.01,100),('drawdown',.01,100),('edge',.01,100),('delay',0,10000),('minimum',.01,1e6),('min_roi',10,10000),('min_profit',0,1e6),('take_profit',.01,10000),('forward_min_pct',.25,5),('forward_exposure_pct',5,30)):
        try:
            value=float(cfg.get(key,DEFAULT[key]))
            if math.isfinite(value) and lo<=value<=hi:config[key]=min(8.,value) if key=='risk' else value
        except (TypeError,ValueError):pass
    for key,allowed in (('assets',ASSETS),('durations',DURATIONS)):
        values=cfg.get(key)
        if isinstance(values,(tuple,list)):
            filtered=[v for v in allowed if v in values]
            if filtered:config[key]=filtered
    if isinstance(cfg.get('stop'),bool):config['stop']=cfg['stop']
    mode=cfg.get('paper_sizing',DEFAULT['paper_sizing'])
    if mode in ('Target allocation','Legacy adaptive','Adaptive risk'):config['paper_sizing']=mode
    try:
        target=float(cfg.get('paper_target_pct',DEFAULT['paper_target_pct']))
        if math.isfinite(target) and .25<=target<=8:config['paper_target_pct']=target
    except (ValueError,TypeError):pass
    try:
        edge=float(cfg.get('paper_min_edge_pp',DEFAULT['paper_min_edge_pp']))
        if math.isfinite(edge) and .25<=edge<=5:config['paper_min_edge_pp']=edge
    except (ValueError,TypeError):pass
    try:
        delay=float(cfg.get('paper_reentry_ms',DEFAULT['paper_reentry_ms']))
        if math.isfinite(delay) and 500<=delay<=10000:config['paper_reentry_ms']=int(delay)
    except (ValueError,TypeError):pass
    if isinstance(cfg.get('paper_scale_in'),bool):config['paper_scale_in']=cfg['paper_scale_in']
    if cfg.get('paper_policy') in policy.POLICIES:config['paper_policy']=cfg['paper_policy']
    if cfg.get('logging_profile') in telemetry.PROFILES:config['logging_profile']=cfg['logging_profile']
    return config

def sized_budget(cash,equity,exposure,prob,price,manual=False):
    if not 0<price<1 or cash<=0: return 0.
    p=price if prob is None else max(0,min(1,prob))
    kelly=max(0,(p-price)/(1-price))
    fraction=min(MAX_POSITION,.003+(MAX_POSITION-.003)*min(1,kelly)*(.35+.65*p))
    if manual and price<=.10: fraction=min(fraction,.003)
    cap=min(cash*MAX_POSITION,max(0,equity*MAX_EXPOSURE-exposure))
    return min(cap,max(DEFAULT['minimum']+.02,cash*fraction))

def risk_budget(cash,equity,exposure,prob,price,spread,remaining,duration,scale=False):
    budget=sized_budget(cash,equity,exposure,prob,price)
    quality=max(.15,min(1.,(prob-price)/.10))
    liquidity=max(.25,1-spread/.12)
    horizon=max(.35,min(1.,remaining/(duration*60*.25)))
    return budget*quality*liquidity*horizon*(.5 if scale else 1.)

def paper_allocation(cash,equity,exposure,prob,price,spread,remaining,duration,scale,cfg,speculative=False,spec_exposure=0,asset_exposure=0):
    """A paper-only sizing experiment. Hard caps and existing edge guards are independent."""
    cfg=fixed_config(cfg)
    legacy=risk_budget(cash,equity,exposure,prob,price,spread,remaining,duration,scale)
    cap=max(0,min(cash,cash*min(MAX_POSITION,cfg['risk']/100),max(0,equity*MAX_EXPOSURE-exposure)))
    mode=cfg['paper_sizing']
    target=max(0,cash)*cfg['paper_target_pct']/100*(.5 if scale else 1.)
    requested=target if mode=='Target allocation' else min(target,legacy) if mode=='Adaptive risk' else legacy
    asset_remaining=max(0,equity*.08-asset_exposure)
    budget=min(cap,requested,asset_remaining)
    if speculative:
        budget=min(budget,max(2.,cfg['minimum'])+.01,max(0,equity*.01-spec_exposure))
    return {'mode':mode,'target_pct':cfg['paper_target_pct'],'requested':requested,'legacy_budget':legacy,
            'budget':budget,'cash':cash,'position_cap':max(0,cash*min(MAX_POSITION,cfg['risk']/100)),
            'exposure_remaining':max(0,equity*MAX_EXPOSURE-exposure),'asset_remaining':asset_remaining,'scale_in':scale,
            'speculative':bool(speculative)}

def edge_fill(asks,budget,rate,max_price,prob,minimum_edge):
    """Use only observed ask levels meeting the minimum fee-adjusted edge.
    A shallow qualifying book yields a smaller fill rather than using worse prices.
    """
    eligible={p:q for p,q in asks.items() if 0<p<=max_price and prob-(p+fee_per_share(p,rate))>=minimum_edge-1e-12}
    return simulate_fill(eligible,budget,rate,max_price)

def managed_exit(position,sale,cost,prob,trend,peak,spot,change,now,full=True,value_aware=False,take_profit=20.):
    if not sale['complete'] or cost<=0: return None
    gain=sale['net']-cost; roi=gain/cost
    if roi>=.60-1e-9: return 'Instant 60% net ROI exit'
    if json.loads(position['detail']).get('entry_type')=='manual': return None
    if gain>0 and prob is not None and prob>=.91 and (not value_aware or policy.confidence_sale_allowed(sale,prob,position.get('qty',0))): return '91% probability profit exit'
    peak_roi=peak/cost
    giveback=.25 if peak_roi<.25 else .20 if peak_roi<.50 else .15 if peak_roi<=1 else .10
    if peak_roi>=take_profit/100 and gain<=peak*(1-giveback): return 'Trailing profit protection'
    if 'end' not in position and roi<=-.30: return 'Protective loss limit: 30% drawdown'
    age=now-position['at']; minimum={5:25,15:45,60:90}.get(position['minutes'],45)
    if not full or age<minimum: return None
    if roi>=.20 and spot<-.20 and change<-.02 and trend<-.15: return 'Confirmed weakening profit exit'
    if 'end' in position:
        left=position['end']-now
        if roi<-.12 and prob is not None and position.get('qty',0)>0:
            hold=prob*position['qty']
            margin=cost*(.06 if left>position['minutes']*30 else .025)
            if sale['net']>hold+margin and (spot<-.15 or change<-.02 or left<30):
                return 'Adaptive exit: executable sale exceeds estimated hold value'
        return research.phase_exit(roi,left,position['minutes']*60,spot,change,prob)
    return loss_exit(sale,cost,prob,trend,spot,change,age)

def entry_profitability(fill,cfg):
    cost=fill['total']; gain=fill['qty']-cost
    if cost<=0 or gain/cost<cfg.get('min_roi',10.)/100-1e-9: return 'Potential ROI below minimum'
    if gain<cfg.get('min_profit',.50)-1e-9: return 'Potential profit below minimum'
    return None

def entry_guard(m,side,prob,book,mode,opened,exposure,equity,now,exposure_limit=MAX_EXPOSURE):
    if m['end']-now<=2: return 'Too close to expiration'
    if not 0<book.ask<1: return 'Invalid price'
    if len(opened)>=12 or exposure>=equity*exposure_limit: return 'Portfolio exposure limit'
    return None

def exit_momentum(spot,history,side,now):
    direction=1 if side=='UP' else -1
    recent=[(t,v) for t,v in spot if now-35<=t<=now and v>0]
    moves=[]
    if recent and now-recent[-1][0]<=5:
        for window in (10,30):
            old=[v for t,v in recent if t<=now-window]
            if old: moves.append(direction*(recent[-1][1]/old[-1]-1)/.0005)
    h=[v for t,v in history if now-30<=t<=now]
    contract=direction*(h[-1]-h[0]) if len(h)>=2 else 0
    return (max(-1,min(1,sum(moves)/len(moves))) if moves else 0),contract

def profit_exit(sale,cost,qty,prob,trend):
    maximum=qty-cost
    return (sale['complete'] and maximum>0 and sale['net']-cost>=.80*maximum
            and prob<.85 and trend<-.15)

def protective_exit(sale,cost,qty,prob,trend,peak,portfolio_pnl,realized,spot_signal=0,contract_change=0,take_profit=20.):
    gain=sale['net']-cost
    if not sale['complete'] or cost<=0: return None
    if gain>0 and prob>=.91: return '91% probability profit exit'
    roi=peak/cost
    giveback=.25 if roi<.25 else .20 if roi<.50 else .15 if roi<=1 else .10
    if roi>=.10 and gain<=peak*(1-giveback): return f'Trailing profit protection: {giveback:.0%} peak giveback'
    favorable=spot_signal>.20 and contract_change>=0 and trend>=-.15
    if gain>=cost*take_profit/100-1e-9 and not favorable: return f'{take_profit:g}% net ROI profit exit'
    return None

def loss_exit(sale,cost,prob,trend,spot_signal,contract_change,age):
    if not sale['complete'] or cost<=0 or age<5: return None
    loss=1-sale['net']/cost
    recovering=spot_signal>.20 and contract_change>=-.025
    adverse=spot_signal<-.20 or contract_change<-.035 or trend<-.25
    if loss>=.30: return 'Protective loss limit: 30% drawdown'
    if recovering: return None
    if loss>=.15 and (adverse or prob<.40): return 'Early loss exit: deteriorating outlook'
    if loss>=.08 and adverse and (prob<.55 or contract_change<-.05): return 'Early loss exit: adverse momentum'
    return None

def simulate_sale(bids,qty,rate):
    remaining=qty; gross=fees=0.; levels=[]
    for price,size in sorted(bids.items(),reverse=True):
        if not 0<price<1 or size<=0: continue
        q=min(remaining,size); gross+=q*price; fees+=q*fee_per_share(price,rate); remaining-=q; levels.append([price,q])
        if remaining<1e-8: break
    return {'complete':remaining<1e-8,'gross':gross,'fee':fees,'net':gross-fees,'levels':levels}

class Journal:
    def __init__(self,path):
        self.revision=0; self.db=sqlite3.connect(path); self.db.row_factory=sqlite3.Row
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;
        CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, created REAL, initial REAL, cash REAL, peak REAL, maxdd REAL DEFAULT 0, settings TEXT);
        CREATE TABLE IF NOT EXISTS predictions(session INTEGER, slug TEXT, asset TEXT, minutes INTEGER, end REAL, at REAL, prob REAL, baseline REAL, mode TEXT, outcome TEXT, PRIMARY KEY(session,slug));
        CREATE TABLE IF NOT EXISTS trades(session INTEGER, slug TEXT, asset TEXT, minutes INTEGER, end REAL, at REAL, side TEXT, prob REAL, quote REAL, avg REAL, qty REAL, cost REAL, fee REAL, outcome TEXT, pnl REAL, detail TEXT, PRIMARY KEY(session,slug));
        CREATE TABLE IF NOT EXISTS prediction_history(session INTEGER, slug TEXT, asset TEXT, minutes INTEGER, end REAL, at REAL, event TEXT, payload TEXT);
        CREATE INDEX IF NOT EXISTS history_session ON prediction_history(session,at);
        CREATE INDEX IF NOT EXISTS history_market ON prediction_history(slug,event);
        CREATE TABLE IF NOT EXISTS equity(session INTEGER, at REAL, value REAL);
        '''); self.db.commit()
        if any(r['pk'] for r in self.rows('PRAGMA table_info(trades)')):
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                self.db.execute('ALTER TABLE trades RENAME TO trades_legacy')
                self.db.execute('CREATE TABLE trades AS SELECT * FROM trades_legacy')
                self.db.execute('DROP TABLE trades_legacy')
        self.db.execute('DROP INDEX IF EXISTS one_open_position')
        self.db.execute('CREATE INDEX IF NOT EXISTS one_open_position ON trades(session,slug) WHERE outcome IS NULL')
        self.db.executescript("""CREATE INDEX IF NOT EXISTS trades_session_at ON trades(session,at DESC);
        CREATE INDEX IF NOT EXISTS trades_session_slug ON trades(session,slug);
        CREATE INDEX IF NOT EXISTS trades_session_end ON trades(session,end);
        CREATE INDEX IF NOT EXISTS trades_session_open ON trades(session) WHERE outcome IS NULL;
        CREATE INDEX IF NOT EXISTS history_session_slug_event ON prediction_history(session,slug,event,at DESC);
        CREATE INDEX IF NOT EXISTS predictions_resolved_end ON predictions(end DESC) WHERE outcome IN ('UP','DOWN');

        CREATE INDEX IF NOT EXISTS trades_pending ON trades(end,slug) WHERE outcome IS NULL;
        CREATE INDEX IF NOT EXISTS predictions_pending ON predictions(end,slug) WHERE outcome IS NULL;
        CREATE INDEX IF NOT EXISTS equity_session_at ON equity(session,at DESC);
        CREATE TABLE IF NOT EXISTS history_markets(session INTEGER,slug TEXT,asset TEXT,minutes INTEGER,end REAL,expired INTEGER DEFAULT 0,settled INTEGER DEFAULT 0,PRIMARY KEY(session,slug));
        CREATE INDEX IF NOT EXISTS history_pending ON history_markets(end,slug) WHERE settled=0;
        CREATE INDEX IF NOT EXISTS history_expiring ON history_markets(session,end) WHERE expired=0 AND settled=0;
        CREATE TABLE IF NOT EXISTS migrations(name TEXT PRIMARY KEY);""")
        with self.db:
            if not self.db.execute("SELECT 1 FROM migrations WHERE name='history_market_index'").fetchone():
                self.db.execute("INSERT OR REPLACE INTO history_markets SELECT session,slug,asset,minutes,end,MAX(event='EXPIRED'),MAX(event='SETTLED') FROM prediction_history GROUP BY session,slug")
                self.db.execute("INSERT INTO migrations VALUES('history_market_index')")

        self.db.executescript(research.SCHEMA); self.db.execute('CREATE INDEX IF NOT EXISTS research_session_slug ON research_trades(session,slug)'); self.db.execute('CREATE INDEX IF NOT EXISTS predictions_slug_at ON predictions(slug,at)'); self.db.executescript(audit.SCHEMA); self.db.executescript(continuity.SCHEMA); self.db.executescript(pathlab.SCHEMA)
        self.db.execute('CREATE INDEX IF NOT EXISTS research_resolution ON research_trades(slug)'); self.db.execute('CREATE INDEX IF NOT EXISTS research_pending ON research_trades(end,slug) WHERE settlement IS NULL')
        self.integrity=self.db.execute('PRAGMA quick_check(1)').fetchone()[0]
        if self.integrity!='ok': raise RuntimeError('Database integrity check failed: '+self.integrity)

    def rows(self,q,args=()): return [dict(r) for r in self.db.execute(q,args)]
    def session(self):
        rows=self.rows('SELECT * FROM sessions ORDER BY id DESC LIMIT 1'); return rows[0] if rows else self.new(DEFAULT)
    def new(self,config):
        with self.db: self.db.execute('INSERT INTO sessions(created,initial,cash,peak,settings) VALUES(?,?,?,?,?)',(time.time(),config['wallet'],config['wallet'],config['wallet'],json.dumps(config)))
        return self.session()
    def record_prediction(self,s,m,p,b,mode,now):
        with self.db: self.db.execute('INSERT OR IGNORE INTO predictions VALUES(?,?,?,?,?,?,?,?,?,NULL)',(s,m['slug'],m['asset'],m['minutes'],m['end'],now,p,b,mode))
    def history(self,s,m,now,event,payload):
        self.db.execute('INSERT INTO history_markets(session,slug,asset,minutes,end,expired,settled) VALUES(?,?,?,?,?,?,?) ON CONFLICT(session,slug) DO UPDATE SET expired=max(expired,excluded.expired),settled=max(settled,excluded.settled)',(s,m['slug'],m['asset'],m['minutes'],m['end'],int(event=='EXPIRED'),int(event=='SETTLED')))
        self.db.execute('INSERT INTO prediction_history VALUES(?,?,?,?,?,?,?,?)',(s,m['slug'],m['asset'],m['minutes'],m['end'],now,event,json.dumps(payload,separators=(',',':'))))
    def enter(self,s,m,side,p,quote,fill,now,detail,allow_repeat=False,allow_multiple=False):
        with self.db:
            if not allow_multiple and self.db.execute('SELECT 1 FROM trades WHERE session=? AND slug=? AND (outcome IS NULL OR ?=0)',(s,m['slug'],int(allow_repeat))).fetchone(): return False
            cash=self.db.execute('SELECT cash FROM sessions WHERE id=?',(s,)).fetchone()[0]
            if fill['total']>cash or fill['qty']<=0: return False
            detail=dict(detail,original_entry_cost=fill['total'])
            cursor=self.db.execute('INSERT INTO trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,NULL,?)',(s,m['slug'],m['asset'],m['minutes'],m['end'],now,side,p,quote,fill['avg'],fill['qty'],fill['cost'],fill['fee'],json.dumps(detail)))
            self.history(s,m,now,'BUY',{'trade_id':cursor.lastrowid,'side':side,'prob':p,'quote':quote,**fill,'detail':telemetry.event_detail(detail)})
            self.db.execute('UPDATE sessions SET cash=cash-? WHERE id=?',(fill['total'],s))
        self.revision+=1; return True
    def position_peak(self,t,gain):
        detail=json.loads(t['detail']); old=detail.get('profit_peak',0.)
        peak=max(old,gain)
        if peak>old:
            detail['profit_peak']=peak
            with self.db: self.db.execute('UPDATE trades SET detail=? WHERE rowid=? AND outcome IS NULL',(json.dumps(detail),t['trade_id']))
            t['detail']=json.dumps(detail)
        return peak
    def sell(self,s,slug,fill,now,reason,context=None,trade_id=None):
        if not fill['complete']: return False
        with self.db:
            rows=self.rows('SELECT rowid AS trade_id,* FROM trades WHERE session=? AND slug=? AND outcome IS NULL AND (? IS NULL OR rowid=?)',(s,slug,trade_id,trade_id))
            if not rows or len(rows)!=1: return False
            t=rows[0]; qty=sum(q for _,q in fill['levels'])
            if qty<=0 or qty>t['qty']+1e-7: return False
            fraction=min(1.,qty/t['qty']); cost=t['cost']*fraction; fee=t['fee']*fraction
            detail=json.loads(t['detail']); detail['exit']={**fill,'at':now,'reason':reason,'actor':'manual' if reason.startswith('Manual') else 'bot','context':context}; pnl=fill['net']-cost-fee
            roi=100*pnl/(cost+fee) if cost+fee else None
            detail['exit'].update(pnl=pnl,roi_pct=roi,entry_cost=cost,entry_fee=fee)
            if fraction<1-1e-8:
                remaining=json.loads(t['detail']); remaining['profit_peak']=remaining.get('profit_peak',0)*(1-fraction); remaining['partial_taken']=True
                self.db.execute('UPDATE trades SET qty=?,cost=?,fee=?,detail=? WHERE rowid=?',(t['qty']-qty,t['cost']-cost,t['fee']-fee,json.dumps(remaining),t['trade_id']))
                detail['parent_trade_id']=t['trade_id']; detail['partial']=True
                self.db.execute('INSERT INTO trades VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(s,slug,t['asset'],t['minutes'],t['end'],t['at'],t['side'],t['prob'],t['quote'],t['avg'],qty,cost,fee,'SOLD',pnl,json.dumps(detail)))
            else:
                self.db.execute('UPDATE trades SET outcome=?,pnl=?,detail=? WHERE rowid=?',('SOLD',pnl,json.dumps(detail),t['trade_id']))
            self.history(s,t,now,'SELL',{'trade_id':t['trade_id'],'partial':fraction<1-1e-8,'side':t['side'],'pnl':pnl,'roi_pct':roi,'entry_cost':cost,'entry_fee':fee,'reason':reason,'actor':detail['exit']['actor'],'context':context,**fill}); self.db.execute('UPDATE sessions SET cash=cash+? WHERE id=?',(fill['net'],s))
        self.revision+=1; return True
    def settle(self,slug,outcome):
        if outcome not in ('UP','DOWN'): return
        with self.db:
            for m in self.rows("SELECT session,slug,asset,minutes,end FROM history_markets WHERE slug=? AND settled=0",(slug,)):
                self.history(m['session'],m,time.time(),'SETTLED',{'outcome':outcome})
            research.settle(self.db,slug,outcome,time.time())
            self.db.execute('UPDATE predictions SET outcome=? WHERE slug=? AND outcome IS NULL',(outcome,slug))
            for t in self.rows('SELECT rowid AS trade_id,* FROM trades WHERE slug=? AND outcome IS NULL',(slug,)):
                payout=t['qty'] if t['side']==outcome else 0.; pnl=payout-t['cost']-t['fee']
                detail=json.loads(t['detail']); detail['settlement']={'at':time.time(),'payout':payout,'pnl':pnl,'roi_pct':100*pnl/(t['cost']+t['fee']) if t['cost']+t['fee'] else None}; self.db.execute('UPDATE trades SET outcome=?,pnl=?,detail=? WHERE rowid=?',(outcome,pnl,json.dumps(detail),t['trade_id'])); self.db.execute('UPDATE sessions SET cash=cash+? WHERE id=?',(payout,t['session'])); self.history(t['session'],t,time.time(),'POSITION_SETTLED',{'trade_id':t['trade_id'],'side':t['side'],'outcome':outcome,**detail['settlement']})
        self.revision+=1
    def sample(self,s,now,value):
        with self.db:
            self.db.execute('INSERT INTO equity VALUES(?,?,?)',(s,now,value)); self.db.execute('UPDATE sessions SET maxdd=max(maxdd,CASE WHEN max(peak,?)>0 THEN 100*(1-?/max(peak,?)) ELSE 0 END),peak=max(peak,?) WHERE id=?',(value,value,value,value,s))

class Engine:
    def __init__(self,path):
        self.forecast_cache={}; self.path=path; self.commands=queue.Queue(); self.state={}; self.running=False; self.stop=False; self.markets={}; self.books={}; self.spot={a:collections.deque(maxlen=10000) for a in ASSETS}; self.hist=collections.defaultdict(lambda:collections.deque(maxlen=120)); self.pending={}; self.leaders=[]; self.activity=[]; self.tape=collections.deque(maxlen=150); self.flow={}; self.market_trades=collections.defaultdict(lambda:collections.deque(maxlen=5000)); self.status={}; self.logs=collections.deque(maxlen=150); self.lastws=0; self.lastspot=0; self.spot_minutes={a:collections.deque(maxlen=1500) for a in ASSETS}; self.candle_volume={a:[] for a in ASSETS}
    def start(self):
        self.thread=threading.Thread(target=self.worker,daemon=True); self.thread.start()
    def worker(self):
        try: asyncio.run(self.run())
        except Exception as e: self.state={'fatal':str(e)}
    def log(self,message):
        now=time.time(); self.logs.appendleft((now,message))
        if hasattr(self,'audit'): self.audit.submit(getattr(self,'s',None),'SYSTEM',None,now,{'message':message})
    def notify_feed(self):
        if hasattr(self,'feed_wake'):self.feed_wake.set()
    async def run(self):
        self.feed_wake=asyncio.Event()
        self.j=Journal(self.path); self.audit=audit.AuditWriter(self.path); self.audit.start(); self.status['Database integrity']=self.j.integrity; self.s=self.j.session()['id']; self.cfg=fixed_config(json.loads(self.j.session()['settings'])); self.log('Session loaded. Simulation paused; data collection active.')
        self.stats_executor=concurrent.futures.ThreadPoolExecutor(max_workers=1,thread_name_prefix='history'); self.stats_future=None
        tasks=[asyncio.create_task(f()) for f in (self.discovery,self.market_feed,self.book_recovery,self.spot_feed,self.analytics,self.settlement,self.candle_history)]
        try:
            while not self.stop:
                self.command_loop()
                if self.stop: break
                cycle=time.monotonic(); self.feed_wake.clear()
                self.evaluate(); self.record_decisions()
                self.publish()
                self.cycle_times=getattr(self,'cycle_times',collections.deque(maxlen=120))
                elapsed=time.monotonic()-cycle
                self.cycle_times.append(elapsed*1000)
                if cycle-getattr(self,'timing_at',0)>=1:
                    values=sorted(self.cycle_times); self.timing_at=cycle
                    self.status['Live cycle']=f'{elapsed*1000:.0f} ms last | {values[int(.95*(len(values)-1))]:.0f} ms p95 | 50–100 ms cadence'
                await asyncio.sleep(max(.005,.05-elapsed))
                if not self.feed_wake.is_set():
                    try: await asyncio.wait_for(self.feed_wake.wait(),max(.001,.10-(time.monotonic()-cycle)))
                    except asyncio.TimeoutError:pass
        finally:
            for t in tasks: t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True); self.stats_executor.shutdown(wait=False,cancel_futures=True); self.j.db.close(); self.audit_shutdown_ok=self.audit.close()
    def command_loop(self):
        while not self.commands.empty():
            cmd,arg=self.commands.get_nowait()
            if cmd=='quit': self.stop=True; return
            elif cmd=='manual_buy':
                sid,slug,side,amount=arg
                if sid==self.s: self.manual_buy(slug,side,amount)
            elif cmd=='manual_sell':
                sid,slug,*extra=arg
                if sid==self.s: self.manual_sell(slug,*extra)
            elif cmd=='pause': self.running=False; self.pending.clear(); self.log('Simulation paused; settlement continues.')
            elif cmd=='start':
                self.cfg=fixed_config({**self.cfg,**arg}); self.pending.clear(); self.running=True
                with self.j.db: self.j.db.execute('UPDATE sessions SET settings=? WHERE id=?',(json.dumps(self.cfg),self.s))
                self.log('Autonomous paper simulation running.')
            elif cmd=='new':
                self.running=False; self.pending.clear(); self.cfg=fixed_config({**self.cfg,**arg}); self.s=self.j.new(self.cfg)['id']; self.lastsample=0; self.log('New virtual wallet created; earlier sessions retained.')
            elif cmd=='session':
                row=self.j.rows('SELECT * FROM sessions WHERE id=?',(arg,));
                if row: self.running=False; self.pending.clear(); self.s=arg; self.lastsample=0; self.cfg=fixed_config(json.loads(row[0]['settings'])); self.log(f'Opened session {arg} (paused).')
    def context(self,asset,now):
        if now==getattr(self,'signal_cache_at',None):
            signals=self.signal_cache
        else:
            signals={}
            for a,q in self.spot.items():
                latest=q[-1] if q else None
                returns={}
                for seconds in (5,15,30,60,300,900,3600,14400,86400):
                    old=next(((t,p) for t,p in reversed(q) if t<=now-seconds),None)
                    if seconds>=900 and old is None: old=next(((t,p) for t,p in reversed(self.spot_minutes[a]) if t<=now-seconds),None)
                    returns[str(seconds)]=latest[1]/old[1]-1 if latest and old and old[1]>0 and now-seconds-old[0]<=max(300 if seconds>=900 else 5,seconds*.1) else None
                signals[a]={'price':latest[1] if latest else None,'age':now-latest[0] if latest else None,'returns':returns}
            self.signal_cache_at=now;self.signal_cache=signals
        periods=[]
        for m in self.markets.values():
            if m['asset']!=asset: continue
            v=next((v for v in getattr(self,'views',[]) if v['slug']==m['slug']),{})
            d={k:v.get(k) for k in ('prob','baseline','reason','choices','mode','side','edge')}
            d['decision']=decision.explain_market(v,self.running) if v and self.cfg.get('logging_profile')=='Research' else None
            d.update(slug=m['slug'],minutes=m['minutes'],remaining=m['end']-now,target=m['target'],flow=flow_summary(self.market_trades[m['slug']],now,m['start']),probability_history=list(self.hist[m['slug']])[-3:])
            for side,token in m['tokens'].items():
                b=self.books.get(token); d[side]={'bid':b.bid if b else None,'ask':b.ask if b else None,'age':now-b.ts if b else None}
            periods.append(d)
        result={'signals':signals,'periods':periods}
        return result if self.cfg.get('logging_profile')=='Research' else telemetry.compact_context(result)
    def manual_buy(self,slug,side,amount):
        now=time.time(); m=next((m for m in self.markets.values() if m['slug']==slug),None)
        def blocked(reason): self.log('Manual buy blocked: '+reason)
        if not m or side not in ('UP','DOWN') or not m['accept'] or m['end']<=now or m['fee'] is None: return blocked('market unavailable')
        b=self.books.get(m['tokens'][side]); session=self.j.rows('SELECT * FROM sessions WHERE id=?',(self.s,))[0]
        if not b or not b.current(now) or b.ask is None: return blocked('fresh ask required')
        if amount is None:
            opened=self.j.rows('SELECT * FROM trades WHERE session=? AND outcome IS NULL',(self.s,))
            equity=session['cash']+sum(t['cost']+t['fee'] for t in opened)
            exposure=sum(t['cost']+t['fee'] for t in opened)
            v=next((v for v in getattr(self,'views',[]) if v['slug']==slug),{})
            p=v.get('prob'); p=(p if side=='UP' else 1-p) if p is not None else None
            amount=min(sized_budget(session['cash'],equity,exposure,p,b.ask+fee_per_share(b.ask,m['fee']),True),session['cash']*self.cfg['risk']/100)
        if not math.isfinite(amount) or amount<self.cfg['minimum']: return blocked('minimum purchase or risk limit')
        if amount>session['cash']: return blocked('insufficient cash')
        fill=simulate_fill(b.asks,amount,m['fee'],min(.99,b.ask+.03))
        if fill['total']<self.cfg['minimum'] or fill['qty']<max(1,m['minsize']): return blocked('insufficient executable size')
        context=self.context(m['asset'],now); v=next((v for v in getattr(self,'views',[]) if v['slug']==slug),{}); p=v.get('prob'); p=(p if side=='UP' else 1-p) if p is not None else None
        detail={'entry_type':'manual','strategy':STRATEGY,'context':context,'requested_amount':amount,'sizing':'user override','fee_rate':m['fee'],'levels':fill['levels'],'bot_snapshot':{k:v.get(k) for k in ('reason','side','prob','forecast_status','forward_plans','allocation','value_checks','path_estimates')}}
        if not b.current(time.time()) or m['end']<=time.time():return blocked('quote expired before commit')
        if self.j.enter(self.s,m,side,p,b.ask,fill,now,detail,allow_repeat=True,allow_multiple=True): self.log(f'MANUAL BUY {slug} {side} ${fill["total"]:.2f}')
        else: blocked('existing open position or insufficient cash')
    def manual_sell(self,slug,trade_id=None,fraction=1.):
        rows=self.j.rows('SELECT rowid AS trade_id,* FROM trades WHERE session=? AND slug=? AND outcome IS NULL',(self.s,slug))
        if trade_id is not None: rows=[t for t in rows if t['trade_id']==trade_id]
        m=next((m for m in self.markets.values() if m['slug']==slug),None)
        if not math.isfinite(fraction) or not 0<fraction<=1 or len(rows)!=1 or not m or not m['accept'] or m['end']<=time.time() or m['fee'] is None:
            self.log('Manual sale blocked: position or market unavailable'); return
        t=rows[0]; b=self.books.get(m['tokens'][t['side']]); now=time.time()
        if not b or not b.sellable(now): self.log('Manual sale blocked: waiting for fresh book'); return
        sale=simulate_sale(b.bids,t['qty']*fraction,m['fee'])
        if not sale['complete']: self.log('Manual sale blocked: insufficient bid liquidity'); return
        if not b.sellable(time.time()) or m['end']<=time.time():return self.log('Manual sale blocked: quote expired')
        v=next((v for v in getattr(self,'views',[]) if v['slug']==slug),{})
        context=dict(self.context(m['asset'],now),bot_snapshot={k:v.get(k) for k in ('reason','side','prob','forecast_status','forward_plans','allocation','value_checks','path_estimates')})
        if self.j.sell(self.s,slug,sale,now,'Manual user override',context,t['trade_id']):
            with self.j.db: self.j.history(self.s,m,now,'MANUAL_EXIT_CONTEXT',self.context(m['asset'],now))
            self.log(f"MANUAL SOLD {slug} | P/L ${sale['net']-(t['cost']+t['fee'])*fraction:.2f}")
    async def discovery(self):
        # Independent per-market tasks: one slow metadata response cannot delay rollover elsewhere.
        async def lookup(a,n):
            key=(a,n); failures=0
            while True:
                now=time.time(); expected=slug(a,n,now); current=self.markets.get(key)
                try:
                    event=await fetch(GAMMA+expected); m=parse_event(event,a,n); now=time.time(); failures=0
                    if m['start']<=now<m['end'] and m['slug']==expected and expected==slug(a,n,now):
                        self.markets[key]=continuity.retain_target(self.j.db,m,now); self.notify_feed()
                except Exception as exc:
                    failures=min(4,failures+1)
                    self.status['Metadata retry']=f'{a} {DURATIONS[n]}: {str(exc)[:90]}'
                now=time.time(); current=self.markets.get(key)
                active=[m for m in self.markets.values() if m['end']>now]
                targets=sum(m.get('target') is not None for m in active)
                self.status['Discovery']=f'{len(active)}/12 current markets | {targets}/{len(active)} official targets'
                boundary=(int(now)//(n*60)+1)*n*60
                interval=adaptive.metadata_interval(now,boundary-n*60,boundary,bool(current and current['end']>now and current.get('target') is not None),failures)
                await asyncio.sleep(interval)
        await asyncio.gather(*(lookup(a,n) for a in ASSETS for n in DURATIONS))
    def wanted(self): return {t for m in self.markets.values() if m['end']>time.time() for t in m['tokens'].values()}
    async def market_feed(self):
        while True:
            try:
                ids=self.wanted()
                if not ids: await asyncio.sleep(1); continue
                self.status['Order book']='Connecting'
                async with websockets.connect(MARKET_WS,open_timeout=10,max_size=8*1024*1024) as ws:
                    await ws.send(json.dumps({'assets_ids':list(ids),'type':'market','custom_feature_enabled':True})); ping=time.monotonic(); resubscribed={token:ping for token in ids}; self.status['Order book']='Connected; awaiting snapshot'
                    while True:
                        wanted=self.wanted()
                        if wanted!=ids:
                            removed=ids-wanted; added=wanted-ids
                            if removed: await ws.send(json.dumps({'assets_ids':list(removed),'operation':'unsubscribe'}))
                            for token in removed: self.books.pop(token,None)
                            if added: await ws.send(json.dumps({'assets_ids':list(added),'operation':'subscribe'}))
                            ids=wanted; resubscribed={t:resubscribed.get(t,time.monotonic()) for t in ids}
                        # REST replacement requires a fresh WS baseline before deltas.
                        mono=time.monotonic(); now=time.time()
                        recover=[t for t in ids if mono-resubscribed.get(t,0)>=10 and (t not in self.books or self.books[t].source!='WS' or not self.books[t].current(now))]
                        if recover:
                            await ws.send(json.dumps({'assets_ids':recover,'operation':'unsubscribe'})); await ws.send(json.dumps({'assets_ids':recover,'operation':'subscribe'}))
                            for t in recover: resubscribed[t]=mono
                        if time.monotonic()-ping>=9: await ws.send('PING'); ping=time.monotonic()
                        try: raw=await asyncio.wait_for(ws.recv(),1)
                        except asyncio.TimeoutError: continue
                        if raw=='PONG': continue
                        messages=json.loads(raw); messages=messages if isinstance(messages,list) else [messages]; self.notify_feed()
                        for x in messages:
                            if not isinstance(x,dict): continue
                            typ=x.get('event_type'); token=x.get('asset_id')
                            if typ=='book' or ('bids' in x and 'asks' in x):
                                if token not in ids: continue
                                snapshot=Book(); snapshot.snapshot(x); prior=self.books.get(token)
                                if not prior or not prior.current(time.time()) or snapshot.ts>=prior.ts: self.books[token]=snapshot
                                self.lastws=time.time(); self.status['Order book']='Live | Polymarket WebSocket'
                            elif typ=='price_change':
                                for c in x.get('price_changes',[]):
                                    token=c['asset_id']; b=self.books.get(token)
                                    if b and b.valid and b.source=='WS' and not b.update(c,x['timestamp']):
                                        await ws.send(json.dumps({'assets_ids':[token],'operation':'unsubscribe'})); await ws.send(json.dumps({'assets_ids':[token],'operation':'subscribe'})); resubscribed[token]=time.monotonic()
                                    self.lastws=time.time()
                            elif typ=='last_trade_price':
                                m=next((m for m in self.markets.values() if token in m['tokens'].values()),None)
                                if m:
                                    side=next(k for k,v in m['tokens'].items() if v==token)
                                    try:
                                        price=float(x['price']); size=float(x['size']); at=stamp(x['timestamp']); action=str(x['side']).upper()
                                        if 0<price<1 and size>0 and action in ('BUY','SELL'):
                                            self.market_trades[m['slug']].append({'at':at,'usd':price*size,'direction':1 if (side=='UP')==(action=='BUY') else -1,'outcome':side,'side':action,'price':price,'size':size})
                                    except (ValueError,TypeError,KeyError): pass
                                    self.tape.appendleft({'at':stamp(x['timestamp']),'asset':m['asset'],'minutes':m['minutes'],'outcome':side,'side':x.get('side',''),'price':x.get('price'),'size':x.get('size')})
                            elif typ=='market_resolved':
                                # Settlement is verified against closed Gamma market, not inferred here.
                                pass
            except Exception as e: self.status['Order book']=f'Reconnecting: {str(e)[:100]}'
            finally:
                for b in self.books.values():
                    if b.source=="WS": b.valid=False
            await asyncio.sleep(1)
    async def book_recovery(self):
        # Per-token recovery avoids waiting for a whole batch of slow requests.
        retry={}; pending={}
        async def request(token):
            try:
                x=await asyncio.wait_for(fetch(CLOB_BOOK,{'token_id':token}),3)
                if token not in self.wanted() or str(x.get('asset_id'))!=token: return
                current=self.books.get(token); now=time.time()
                if current and current.source=='WS' and current.fresh(now): return
                b=Book(); b.snapshot(x,'REST')
                if not b.current(now): return
                if current and current.valid and current.ts>b.ts: return
                self.books[token]=b; self.notify_feed()
            except Exception:
                retry[token]=time.monotonic()+5
        try:
            while True:
                now=time.time(); mono=time.monotonic(); ids=self.wanted()
                for t,task in list(pending.items()):
                    if task.done(): pending.pop(t); retry[t]=max(retry.get(t,0),mono+1)
                    elif t not in ids: task.cancel()
                retry={t:v for t,v in retry.items() if t in ids}
                due=[t for t in ids if t not in pending and mono>=retry.get(t,0) and
                     (t not in self.books or not self.books[t].fresh(now) or (self.books[t].source=='REST' and now-self.books[t].ts>1.5))]
                due.sort(key=lambda t:(retry.get(t,0),t))
                for t in due[:max(0,8-len(pending))]:
                    retry[t]=mono+2
                    pending[t]=asyncio.create_task(request(t))
                fresh=sum(t in self.books and self.books[t].fresh(now) for t in ids)
                rest=sum(t in self.books and self.books[t].fresh(now) and self.books[t].source=='REST' for t in ids)
                self.status['Book recovery']=f'{fresh}/{len(ids)} fresh | {rest} REST fallback | {len(pending)} recovering'
                await asyncio.sleep(.25)
        finally:
            for task in pending.values():task.cancel()
            await asyncio.gather(*pending.values(),return_exceptions=True)
    async def candle_history(self):
        while True:
            for a in ASSETS:
                try:
                    rows=await fetch('https://api.exchange.coinbase.com/products/'+a+'-USD/candles',{'granularity':300})
                    self.spot_minutes[a]=collections.deque(sorted((float(r[0])+300,float(r[4])) for r in rows if float(r[0])+300<=time.time()),maxlen=1500)
                    self.candle_volume[a]=sorted((float(r[0])+300,float(r[4]),float(r[5])) for r in rows if float(r[0])+300<=time.time())
                except Exception as e: self.status['Historical candles']=str(e)[:100]
                await asyncio.sleep(1)
            await asyncio.sleep(300)
    async def spot_feed(self):
        while True:
            try:
                async with websockets.connect(SPOT_WS,open_timeout=10) as ws:
                    await ws.send(json.dumps({'type':'subscribe','product_ids':[a+'-USD' for a in ASSETS],'channels':['ticker']})); self.status['Spot proxy']='Connected | Coinbase (not Chainlink)'
                    while True:
                        x=json.loads(await asyncio.wait_for(ws.recv(),30));
                        if x.get('type')=='ticker':
                            a=x['product_id'].split('-')[0]; t=stamp(x['time']); q=self.spot[a]
                            if not q or t>=q[-1][0]: q.append((t,float(x['price']))); self.lastspot=time.time(); self.notify_feed()
            except Exception as e: self.status['Spot proxy']=f'Reconnecting: {str(e)[:100]}'; await asyncio.sleep(3)
    async def analytics(self):
        while True:
            try:
                resp=await fetch(DATA+'leaderboard',{'category':'CRYPTO','limit':20,'time_period':'DAY'}); self.leaders=resp['data']; self.status['Leaderboard']='Live public crypto P&L | daily'
            except Exception as e: self.status['Leaderboard']=f'Unavailable: {str(e)[:100]}'
            # Public trade endpoint may be geo/access restricted. Do not invent trader flow.
            for _ in range(6):
                conditions=[m['condition'] for m in self.markets.values() if m['end']>time.time()]
                try:
                    if conditions:
                        r=await fetch(DATA+'trades',{'condition':','.join(conditions),'limit':100}); self.activity=r['data']; top={str(x.get('user_id','')).lower() for x in self.leaders}; flows=collections.defaultdict(float); totals=collections.defaultdict(float)
                        for x in self.activity:
                            who=str(x.get('user_id') or x.get('proxy_wallet') or '').lower(); c=x.get('condition_id'); side=str(x.get('side','')).upper(); outcome=str(x.get('outcome','')).upper(); t=stamp(x.get('timestamp') or x.get('time'))
                            if who not in top or outcome not in ('UP','DOWN') or side not in ('BUY','SELL') or abs(time.time()-t)>60: continue
                            v=float(x.get('size',0))*float(x.get('price',0)); flows[c]+=v*(1 if (outcome=='UP')==(side=='BUY') else -1); totals[c]+=v
                        self.flow={c:(flows[c]/totals[c],time.time()) for c in totals if totals[c]>0}; self.status['Trader activity']='Public trades | 60s top-wallet flow'
                except Exception as e: self.flow={}; self.activity=[]; self.status['Trader activity']=f'Unavailable: {str(e)[:100]}'
                await asyncio.sleep(10)
    async def settlement(self):
        while True:
            now=time.time()
            held=self.j.rows('SELECT slug,min(end) AS end FROM trades WHERE outcome IS NULL AND end<=? GROUP BY slug',(now,))
            pending=self.j.rows('SELECT DISTINCT slug FROM predictions WHERE outcome IS NULL AND end<=? UNION SELECT DISTINCT slug FROM trades WHERE outcome IS NULL AND end<=? UNION SELECT slug FROM history_markets WHERE end<=? AND settled=0 UNION SELECT DISTINCT slug FROM research_trades WHERE end<=? AND settlement IS NULL',(now,now,now,now))
            held_slugs={r['slug'] for r in held}; active={r['slug'] for r in pending}
            retry={k:v for k,v in getattr(self,'settlement_retry',{}).items() if k in active}
            batch=forward.settlement_batch(active,held_slugs,retry)
            async def check(key):
                try:
                    event=await fetch(GAMMA+key)
                    market=event['markets'][0]
                    if market.get('slug')!=key: return 'identity mismatch'
                    result=winner(event)
                    if result in ('UP','DOWN'):
                        self.j.settle(key,result);self.log(f"Official settlement: {key} → {result}")
                        return 'resolved'
                    return 'awaiting official outcome'
                except Exception as exc: return 'error: '+str(exc)[:80]
            for key in batch:retry[key]=now
            self.settlement_retry=retry
            results=await asyncio.gather(*(check(key) for key in batch))
            errors=[x for x in results if x.startswith('error:') or x=='identity mismatch']
            oldest=max((now-r['end'] for r in held),default=0)
            self.status['Settlement']=f'{len(pending)} expired markets | {len(held)} with open positions | oldest held {oldest:.0f}s | {len(errors)} retry errors'
            if errors:self.status['Settlement last error']=errors[-1]
            else:self.status.pop('Settlement last error',None)
            await asyncio.sleep(8)
    def cached_flow(self,m,now):
        cache=getattr(self,'flow_cache',{})
        rows=self.market_trades[m['slug']]
        signature=(len(rows),id(rows[-1]) if rows else None)
        previous=cache.get(m['slug'])
        if previous and previous[0]==signature and now-previous[1]<.25:return previous[2]
        result=flow_summary(rows,now,m['start'])
        cache[m['slug']]=(signature,now,result);self.flow_cache=cache
        return result
    def evaluate(self):
        now=time.time(); self.views=[]; session=self.j.rows('SELECT * FROM sessions WHERE id=?',(self.s,))[0]
        ledger_key=(self.s,self.j.revision)
        if ledger_key!=getattr(self,'active_ledger_key',None) or now>=getattr(self,'active_ledger_until',0):
            self.active_ledger=self.j.rows('SELECT rowid AS trade_id,* FROM trades WHERE rowid IN (SELECT rowid FROM trades WHERE session=? AND outcome IS NULL UNION SELECT rowid FROM trades WHERE session=? AND end>?)',(self.s,self.s,now))
            self.active_ledger_key=ledger_key; self.active_ledger_until=min([now+1]+[t['end'] for t in self.active_ledger if t['end']>now])
        trades=self.active_ledger
        traded={t['slug'] for t in trades}; opened=[t for t in trades if t['outcome'] is None]; assets=self.cfg['assets']; durations=self.cfg['durations']
        cash=session['cash']; equity=cash
        forward_mode=self.cfg.get('paper_policy')==policy.FORWARD
        advanced=self.cfg.get('paper_policy')==policy.ADAPTIVE or forward_mode
        exposure_limit=self.cfg['forward_exposure_pct']/100 if forward_mode else MAX_EXPOSURE
        candidates=[]
        by_market=collections.defaultdict(list)
        for t in trades:by_market[t['slug']].append(t)
        if not hasattr(self,'feed_health'):self.feed_health=adaptive.FeedHealth()
        if not hasattr(self,'target_health'):self.target_health=adaptive.FeedHealth()
        # Only the last 300s of spot ticks are used by the live forecast and exit signals.
        recent_spot={}; prepared={}; asset_features={}
        for asset,ticks in self.spot.items():
            recent=[]
            for tick in reversed(ticks):
                if tick[0]<now-300:break
                recent.append(tick)
            recent_spot[asset]=list(reversed(recent))
            prepared[asset]=decision.spot_inputs(recent_spot[asset],now)
        portfolio_pnl=0.; self.profit_peaks=getattr(self,'profit_peaks',{})
        self.profit_peaks={k:v for k,v in self.profit_peaks.items() if k[0]==self.s and k[1] in {t['trade_id'] for t in opened}}
        for t in opened:
            market=next((x for x in self.markets.values() if x['slug']==t['slug']),None)
            if not market or market['end']<=now or not market['accept'] or market['fee'] is None: continue
            book=self.books.get(market['tokens'][t['side']])
            if not book or not book.sellable(now): continue
            quote=simulate_sale(book.bids,t['qty'],market['fee'])
            if quote['complete']: portfolio_pnl+=quote['net']-t['cost']-t['fee']
        estimated=False; exposure=sum(t['cost']+t['fee'] for t in opened)
        for t in opened:
            m=next((x for x in self.markets.values() if x['slug']==t['slug']),None); b=self.books.get(m['tokens'][t['side']]) if m else None
            if b and b.sellable(now): equity+=t['qty']*b.bid
            else: equity+=t['cost']; estimated=True
        self.equity=equity; self.estimated=estimated; self.opened=list(opened); self.trades=trades; self.session=session
        dd=100*(1-equity/max(session['peak'],equity)) if equity>0 or session['peak']>0 else 0
        if self.running and self.cfg['stop'] and dd>=self.cfg['drawdown'] and not estimated: self.running=False; self.pending.clear(); self.log(f'Drawdown stop: {dd:.1f}%')
        if not hasattr(self,'lastsample') or now-self.lastsample>=5:
            if not estimated: self.j.sample(self.s,now,equity)
            self.lastsample=now
        for m in sorted(self.markets.values(),key=lambda m:(m['minutes'],m['asset'])):
            if m['end']<=now: continue
            enabled=m['asset'] in assets and m['minutes'] in durations; up=self.books.get(m['tokens']['UP']); down=self.books.get(m['tokens']['DOWN']); sp=recent_spot[m['asset']]; left=m['end']-now; flow=self.cached_flow(m,now)
            view={**m,'remaining':left,'spot':sp[-1][1] if sp and now-sp[-1][0]<10 else None,'up':None,'down':None,'prob':None,'edge':None,'reason':'Waiting for fresh books','age':None,'mode':'—'}; self.views.append(view)
            if not up or not down or not up.fresh(now) or not down.fresh(now):
                def why(b):
                    if not b: return 'missing'
                    if not b.valid: return 'resync'
                    if b.bid is None or b.ask is None: return 'one-sided'
                    if b.bid>=b.ask: return 'crossed'
                    return f'{now-b.ts:.1f}s old'
                view.update(decision.display_prediction(up,down,sp,m,now,self.forecast_cache.get(m['slug']),spot_prepared=prepared[m['asset']]))
                if view['forecast_status']=='partial': self.forecast_cache[m['slug']]={k:view[k] for k in ('display_prob','forecast_status','forecast_source','forecast_at')}
                view['reason']=f'Books: UP {why(up) if not up or not up.fresh(now) else "OK"}, DOWN {why(down) if not down or not down.fresh(now) else "OK"}'
                sold_sides=set()
                for position in [t for t in opened if t['slug']==m['slug']]:
                    if position['side'] in sold_sides: continue
                    if not m['accept'] or m['fee'] is None: continue
                    held=up if position['side']=='UP' else down
                    if held and held.sellable(now):
                        sale=simulate_sale(held.bids,position['qty'],m['fee']); cost=position['cost']+position['fee']
                        peak=self.j.position_peak(position,sale['net']-cost) if sale['complete'] and json.loads(position['detail']).get('policy')!=policy.FORWARD else 0
                        signal,change=exit_momentum(sp,self.hist[m['slug']],position['side'],now)
                        reason=managed_exit(position,sale,cost,None,0,peak,signal,change,now,False,take_profit=self.cfg['take_profit']) if self.running or json.loads(position['detail']).get('entry_type')=='manual' else None
                        if json.loads(position['detail']).get('policy')==policy.FORWARD: reason=None
                        view.setdefault('exit_checks',[]).append(decision.exit_check(position,sale,cost,None,peak,signal,change,reason))
                        if reason and held.sellable(time.time()) and m['end']>time.time() and self.j.sell(self.s,m['slug'],sale,now,reason+' (held bid)',self.context(m['asset'],now),position['trade_id']):
                            cash+=sale['net']; exposure-=cost; equity+=sale['net']-position['qty']*held.bid; opened.remove(position); sold_sides.add(position['side']); view['reason']=reason; view['action']='SELL'; self.log(f"PAPER SOLD {m['asset']} {position['side']} | P/L ${sale['net']-cost:.2f}")
                self.pending.pop(m['slug'],None); continue
            trace={}; p,base,mode=forecast(up,down,self.hist[m['slug']],sp,m,now,flow,trace=trace,spot_prepared=prepared[m['asset']])
            if m['asset'] not in asset_features:
                base_features=intelligence.features(self.spot_minutes[m['asset']],sp,now)
                base_features.update(intelligence.volume_features(self.candle_volume[m['asset']],now)); asset_features[m['asset']]=base_features
            f=dict(asset_features[m['asset']]); sigma=f['sigma']; target=m.get('target')
            latest_valid=next(((t,p) for t,p in reversed(sp) if t<=now and p>0),None)
            if sigma is not None and target and target>0 and latest_valid and now-latest_valid[0]<=5:
                f['target_z']=math.log(latest_valid[1]/target)/(max(sigma,.00012)*math.sqrt(max(1,left)))
            f['book_imbalance']=(up.imbalance()-down.imbalance())/2; before=p; p=intelligence.adjust(p,base,f); decision.adjust_trace(trace,before,p,'Trend adjustment and market anchoring'); mode+=' + trend / regime';
            before=p; p=base+(p-base)*getattr(self,'calibration_weights',{}).get(m['minutes'],1.); decision.adjust_trace(trace,before,p,'Historical weighting'); trace['final_probability']=p; view['forecast_trace']=trace; mode+=' + historical weighting'; view.update(up=up.ask,down=down.ask,prob=p,age=max(now-up.ts,now-down.ts),mode=mode,flow=flow,baseline=base,features=f)
            view.update(display_prob=p,forecast_status='live',forecast_source=mode,forecast_at=min(now,up.ts,down.ts,sp[-1][0]) if trace.get('spot_proxy_probability') is not None and sp else min(now,up.ts,down.ts))
            self.forecast_cache[m['slug']]={k:view[k] for k in ('display_prob','forecast_status','forecast_source','forecast_at')}
            # Independent fixed-horizon journal for calibration, including markets not traded.
            if enabled and self.running and m['minutes']*60*.20<=left<=m['minutes']*60*.50:
                if not hasattr(self,'recorded_predictions'): self.recorded_predictions=set()
                key=(self.s,m['slug'])
                if key not in self.recorded_predictions:
                    self.j.record_prediction(self.s,m,p,base,mode,now); self.recorded_predictions.add(key)
            if m['fee'] is None: view['reason']='Fee schedule unknown'; self.pending.pop(m['slug'],None); continue
            sides=[(p-up.ask-fee_per_share(up.ask,m['fee']),'UP',p,up),(1-p-down.ask-fee_per_share(down.ask,m['fee']),'DOWN',1-p,down)]
            research_due=enabled and now-getattr(self,'research_ticks',{}).get(m['slug'],0)>=2
            if research_due:
                if not hasattr(self,'research_ticks'): self.research_ticks={}
                self.research_ticks[m['slug']]=now
                research.step(self,m,sides,now,simulate_fill,simulate_sale,fee_per_share,exit_momentum,sp)
            view['choices']={side:{'prob':prob,'edge':edge,'roi':edge/(b.ask+fee_per_share(b.ask,m['fee']))} for edge,side,prob,b in sides}
            view['history']=list(self.hist[m['slug']])[-120:]
            plans={}
            if forward_mode or any(json.loads(t['detail']).get('policy')==policy.FORWARD for t in by_market[m['slug']] if t['outcome'] is None):
                for _,direction,probability,book in sides:
                    plans[direction]=forward.plan(probability,base if direction=='UP' else 1-base,book.bid,book.ask,m['fee'],left,m['minutes'],prepared[m['asset']],m.get('target'),direction)
                view['forward_plans']=plans
            if forward_mode and research_due:research.forward_step(self,m,sides,plans,now,simulate_sale)
            threshold=self.cfg['edge']/100
            eligible=[x for x in sides if entry_guard(m,x[1],x[2],x[3],mode,opened,exposure,equity,now,exposure_limit) is None and x[0]>0 and 1/(x[3].ask+fee_per_share(x[3].ask,m['fee']))-1>=max(.10,self.cfg.get('min_roi',10.)/100)]
            target_mode=self.cfg.get('paper_sizing',DEFAULT['paper_sizing'])=='Target allocation'
            standard_edge=self.cfg.get('paper_min_edge_pp',1.)/100
            qualified=[x for x in eligible if x[0]>=standard_edge]
            edge,side,prob,b=max((qualified or eligible or sides) if target_mode or advanced else (eligible or sides),key=(lambda x:(adaptive.conservative_probability(x[2],base if x[1]=='UP' else 1-base) or 0)-x[3].ask-fee_per_share(x[3].ask,m['fee'])) if advanced else (lambda x:x[0]) if target_mode else (lambda x:.75*x[2]+.25*x[0]))
            if forward_mode:
                _,side,prob,b=max(sides,key=lambda x:(plans.get(x[1]) or {}).get('edge',-1))
                edge=(plans.get(side) or {}).get('edge',-1)
                view['forward_plan']=plans.get(side)
            prior=by_market[m['slug']]
            if advanced:view['memory']=adaptive.market_memory(prior)
            closed=[t for t in prior if t['outcome']=='SOLD']
            closed_detail=[(t,json.loads(t['detail'])) for t in closed]
            full_closed=[t for t,d in closed_detail if not d.get('partial')]
            last_exit=max((json.loads(t['detail']).get('exit',{}).get('at',0) for t in closed),default=0)
            speculative=speculative_candidate(m,sides,sp,now) if not advanced else None
            if speculative:
                edge,side,prob,b=speculative; standard_edge=max(.01,standard_edge)
            view['edge']=edge; view['side']=side
            sold_sides=set()
            for position in [t for t in opened if t['slug']==m['slug'] and 'trade_id' in t]:
                if position['side'] in sold_sides: continue
                if not m['accept']: continue
                held=up if position['side']=='UP' else down; hp=p if position['side']=='UP' else 1-p
                sale=simulate_sale(held.bids,position['qty'],m['fee']); cost=position['cost']+position['fee']; hold=hp*position['qty']
                view['exit_value']=sale['net']; view['hold_value']=hold
                trend=flow['pressure']*(1 if position['side']=='UP' else -1)
                key=(self.s,position['trade_id']); gain=sale['net']-cost
                if sale['complete'] and json.loads(position['detail']).get('policy')!=policy.FORWARD: self.profit_peaks[key]=self.j.position_peak(position,gain)
                peak=self.profit_peaks.get(key,0)
                spot_signal,contract_change=exit_momentum(sp,self.hist[m['slug']],position['side'],now)
                exit_reason=managed_exit(position,sale,cost,hp,trend,peak,spot_signal,contract_change,now,value_aware=self.cfg.get('paper_policy') in (policy.VALUE,policy.ADAPTIVE),take_profit=self.cfg['take_profit']) if self.running or json.loads(position['detail']).get('entry_type')=='manual' else None
                if json.loads(position['detail']).get('policy')==policy.FORWARD:
                    exit_reason,value_evidence=forward.exit_decision(position,sale,plans.get(position['side']),now) if self.running else (None,{'reason':'Paused'})
                    view.setdefault('value_checks',[]).append(dict(value_evidence,trade_id=position['trade_id']))
                elif advanced and self.running and json.loads(position['detail']).get('entry_type')!='manual' and m.get('target') and sp and 0<=now-sp[-1][0]<=3:
                    exit_reason,value_evidence=adaptive.exit_value(position,sale,cost,hp,base if position['side']=='UP' else 1-base,peak,spot_signal,contract_change,now,exit_reason)
                    view.setdefault('value_checks',[]).append(value_evidence)
                elif advanced and self.running and json.loads(position['detail']).get('entry_type')!='manual':
                    exit_reason=managed_exit(position,sale,cost,None,0,peak,spot_signal,contract_change,now,False,take_profit=self.cfg['take_profit'])
                    view.setdefault('value_checks',[]).append({'reason':'Display-only value estimate; missing official target or fresh spot'})
                check=decision.exit_check(position,sale,cost,hp,peak,spot_signal,contract_change,exit_reason)
                if not exit_reason and self.cfg.get('paper_policy') in (policy.VALUE,policy.ADAPTIVE) and sale['complete'] and gain>0 and hp>=.91 and not policy.confidence_sale_allowed(sale,hp,position['qty']):
                    check['reason']='Hold: estimated settlement value exceeds sale'
                view.setdefault('exit_checks',[]).append(check)
                view.update(exit_peak=peak,exit_reason=exit_reason,portfolio_exit_pnl=portfolio_pnl,exit_complete=sale['complete'])
                if json.loads(position['detail']).get('policy')!=policy.FORWARD and not exit_reason and (not advanced or sale['net']>=hp*position['qty']-.01*position['qty']) and self.running and sale['complete'] and gain>=.30*cost and spot_signal>.20 and contract_change>=0 and json.loads(position['detail']).get('entry_type')!='manual' and not json.loads(position['detail']).get('partial_taken'):
                    partial=simulate_sale(held.bids,position['qty']*.5,m['fee'])
                    if partial['complete'] and held.sellable(time.time()) and m['end']>time.time() and self.j.sell(self.s,m['slug'],partial,now,'Scale out: secure profit',self.context(m['asset'],now),position['trade_id']):
                        cash+=partial['net']; exposure-=cost*.5; equity+=partial['net']-position['qty']*.5*held.bid; position['qty']*=.5; position['cost']*=.5; position['fee']*=.5; sold_sides.add(position['side']); view['action']='PARTIAL_SELL'; view['reason']='Scale out: secure profit'; self.log(f"PARTIAL SOLD {m['asset']} {position['side']} | P/L ${partial['net']-cost*.5:.2f}"); continue
                if exit_reason:
                    if held.sellable(time.time()) and m['end']>time.time() and self.j.sell(self.s,m['slug'],sale,now,exit_reason,dict(self.context(m['asset'],now),forward_exit=value_evidence) if json.loads(position['detail']).get('policy')==policy.FORWARD else self.context(m['asset'],now),position['trade_id']):
                        portfolio_pnl-=gain
                        cash+=sale['net']; equity+=sale['net']-position['qty']*held.bid; exposure-=cost; opened.remove(position); sold_sides.add(position['side']); view['reason']=exit_reason; view['action']='SELL'; self.log(f"PAPER SOLD {m['asset']} {position['side']} | P/L ${sale['net']-cost:.2f}"); continue
            if sold_sides: continue
            same=[t for t in opened if t['slug']==m['slug'] and t['side']==side]
            other=[t for t in opened if t['slug']==m['slug'] and t['side']!=side]
            scale=not forward_mode and self.cfg.get('paper_scale_in',False) and bool(same) and len(same)<3 and all(json.loads(t['detail']).get('entry_type')!='manual' for t in same) and now-max(t['at'] for t in same)>=30 and all(t['prob'] is not None and prob>=t['prob']+.04 for t in same)
            position=bool(same and not scale or other and not speculative)
            threshold=self.cfg['edge']/100
            guard=entry_guard(m,side,prob,b,mode,opened,exposure,equity,now,exposure_limit)
            if left<=2: guard='Too close to expiration'
            if not m.get('target') or m['target']<=0: guard='Waiting for target price'
            elif not sp or not 0<=now-sp[-1][0]<=3: guard='Waiting for fresh spot price'
            elif scale and edge<max(.05,threshold): guard='Scale-in requires stronger independent edge'
            quoted_roi=1/(b.ask+fee_per_share(b.ask,m['fee']))-1
            if not forward_mode and not guard and quoted_roi<max(.10,self.cfg.get('min_roi',10.)/100): guard='Potential ROI below minimum'
            if forward_mode and not plans.get(side): guard=guard or 'Waiting for forward scenario inputs'
            if not guard and edge<=0: guard='No positive modeled edge'
            if not guard and edge<standard_edge: guard=f'Net edge below {100*standard_edge:g} pp minimum'
            if self.cfg.get('paper_policy') in (policy.VALUE,policy.ADAPTIVE,policy.FORWARD) and full_closed and not scale:
                reentry_reason,reentry_edge=policy.reentry_gate(closed_detail,side,prob,b.ask+fee_per_share(b.ask,m['fee']),edge,now,m['minutes'])
                standard_edge=max(standard_edge,reentry_edge)
                if not guard and reentry_reason:guard=reentry_reason
            reason=decision.entry_status(enabled,position,len(full_closed) if self.cfg.get('paper_policy') in (policy.VALUE,policy.ADAPTIVE,policy.FORWARD) else len(closed),now-last_exit<15,not prior and now-m['start']<{5:15,15:30,60:60}[m['minutes']],edge,self.running,m['accept'],guard,cash)
            if same and not self.cfg.get('paper_scale_in',False) and reason=='Holding position': reason='Holding position: scale-in disabled'
            view['reason']=reason; view['entry_type']='speculative' if speculative else 'scale-in' if scale else 're-entry' if closed else 'directional'; view['threshold']=max(.05,threshold) if scale else standard_edge; view['spread']=b.ask-b.bid; view['candidate_prob']=prob
            spec_exposure=sum(t['cost']+t['fee'] for t in opened if json.loads(t.get('detail','{}')).get('entry_type')=='speculative') if speculative else 0
            view['allocation']=paper_allocation(cash,equity,exposure,prob,b.ask+fee_per_share(b.ask,m['fee']),b.ask-b.bid,left,m['minutes'],scale,self.cfg,bool(speculative),spec_exposure,sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']))
            if forward_mode:
                plan=plans.get(side)
                view['allocation']=forward.allocation(cash,equity,exposure,sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']),sum(t['cost']+t['fee'] for t in opened if t['side']==side),plan,self.cfg)
                quality_prob=plan['continuation_value'] if plan else None
                view['conservative_probability']=plan['settlement_probability'] if plan else None
                view['opportunity_score']=max(0,edge)*max(0,1-(b.ask-b.bid)/.10)*(1-.25*plan['downside_at_horizon'] if plan else 0)
                if b.ask-b.bid>.05 and reason=='Checking delayed fill':reason=view['reason']='Forward spread too wide'
            elif advanced:
                side_base=base if side=='UP' else 1-base
                price=b.ask+fee_per_share(b.ask,m['fee'])
                quality_prob=adaptive.conservative_probability(prob,side_base)
                score=adaptive.rank(prob,side_base,price,b.ask-b.bid,sum(q*x for x,q in b.asks.items() if x<=b.ask+.01),left,m['minutes'],sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']),equity)
                view['opportunity_score']=score;view['conservative_probability']=quality_prob
                view['profile']=getattr(self,'adaptive_profiles',{}).get((m['asset'],m['minutes']))
                view['allocation']['quality_factor']=adaptive.size_factor(score,view['profile'])
                view['allocation']['budget']*=view['allocation']['quality_factor']
                if reason=='Checking delayed fill' and (quality_prob is None or quality_prob-price<standard_edge):
                    reason=view['reason']='Conservative net edge below minimum'
            if reason=='Checking delayed fill' and view['allocation']['budget']<self.cfg['minimum']:
                reason=view['reason']='Allocation headroom below minimum'
            if reason!='Checking delayed fill': self.pending.pop(m['slug'],None); continue
            pending=self.pending.get(m['slug']);
            if not pending or pending['side']!=side:
                self.pending[m['slug']]={'at':now,'side':side,'quote':b.ask,'prob':prob}; continue
            if now-pending['at']<max(self.cfg.get('paper_reentry_ms',2000)/1000 if closed else CONFIRM_SECONDS,self.cfg['delay']/1000): continue
            self.pending.pop(m['slug'],None)
            # Max cost includes fee; walk real asks, accepting only still-positive modeled edge.
            if not up.fresh(time.time()) or not down.fresh(time.time()) or m['end']-time.time()<=2 or b.ask>pending['quote']+.02 or prob<pending['prob']-.025:
                view['reason']='Delayed signal deteriorated'; continue
            maxprice=min(.99,b.ask+.01,pending['quote']+.02)
            budget=view['allocation']['budget']
            minimum_edge=max(.05,threshold) if scale else standard_edge
            if advanced:
                candidates.append((view['opportunity_score'],m,view,side,prob,quality_prob,b,up,down,maxprice,minimum_edge,scale,pending))
                continue
            fill=edge_fill(b.asks,budget,m['fee'],maxprice,prob,minimum_edge) if target_mode else simulate_fill(b.asks,budget,m['fee'],maxprice)
            view['fill_check']={'budget':budget,'fill':fill,'max_price':maxprice,'minimum_shares':m['minsize'],'unfilled_budget':max(0,budget-fill['total'])}
            if fill['qty']<max(1,m['minsize']) or fill['total']+1e-8<self.cfg['minimum']: view['reason']='Insufficient executable size'; continue
            actual_edge=prob-fill['total']/fill['qty']
            block=entry_profitability(fill,self.cfg)
            if block or actual_edge+1e-12<(max(.05,threshold) if scale else standard_edge): view['reason']=block or 'No positive modeled edge after fill'; continue
            # Log executable settlement upside, not a guaranteed return.
            details={'entry_type':'speculative' if speculative else 'scale-in' if scale else 're-entry' if closed else 'directional','strategy':STRATEGY,'model':mode,'baseline_up':base,'prob_up':p,'spot_proxy':view['spot'],'price_to_beat':m['target'],'book_age_s':view['age'],'delay_ms':(now-pending['at'])*1000,'levels':fill['levels'],'expected_edge':actual_edge,'fee_rate':m['fee'],'market_flow':flow,'forced_entry':False,'potential_roi':fill['qty']/fill['total']-1,'potential_profit':fill['qty']-fill['total'],'decision_quote':pending['quote'],'decision_prob':pending['prob'],'budget':budget,'allocation':view['allocation'],'risk_cap_pct':self.cfg['risk']}
            details['policy']=self.cfg.get('paper_policy',policy.BASELINE); details['context']=self.context(m['asset'],now); details['decision']=decision.explain_market(dict(view,action='BUY',reason='Passed delayed fill checks'),self.running)
            if not up.fresh(time.time()) or not down.fresh(time.time()) or m['end']-time.time()<=2:
                view['reason']='Quote expired before commit'; continue
            if self.j.enter(self.s,m,side,prob,b.ask,fill,time.time(),details,allow_repeat=True,allow_multiple=True):
                self.profit_peaks.pop((self.s,m['slug']),None); cash-=fill['total']; exposure+=fill['total']; opened.append({'asset':m['asset'],'side':side,'end':m['end'],'slug':m['slug'],'cost':fill['cost'],'fee':fill['fee'],'qty':fill['qty'],'detail':json.dumps(details)}); traded.add(m['slug']); view['reason']='Paper position opened'; view['action']='BUY'; self.log(f"PAPER {m['asset']} {DURATIONS[m['minutes']]} {side} | ${fill['total']:.2f} at {fill['avg']:.3f}")
        for rank,(score,m,v,side,prob,conservative,b,up,down,maxprice,minimum_edge,scale,pending) in enumerate(sorted(candidates,key=lambda x:(-x[0],x[1]['slug'])),1):
            v['opportunity_rank']=rank
            commit_now=time.time()
            if not self.running or not m['accept'] or m['end']-commit_now<=2 or not up.fresh(commit_now) or not down.fresh(commit_now) or (forward_mode and (not recent_spot[m['asset']] or not 0<=commit_now-recent_spot[m['asset']][-1][0]<=3)):
                v['reason']='Ranked candidate expired';continue
            guard=entry_guard(m,side,prob,b,v['mode'],opened,exposure,equity,commit_now,exposure_limit)
            if guard:v['reason']=guard;continue
            allocation=paper_allocation(cash,equity,exposure,conservative,b.ask+fee_per_share(b.ask,m['fee']),b.ask-b.bid,m['end']-commit_now,m['minutes'],scale,self.cfg,asset_exposure=sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']))
            if forward_mode:
                allocation=forward.allocation(cash,equity,exposure,sum(t['cost']+t['fee'] for t in opened if t['asset']==m['asset']),sum(t['cost']+t['fee'] for t in opened if t['side']==side),v['forward_plan'],self.cfg)
            else:
                allocation['quality_factor']=adaptive.size_factor(score,v.get('profile'))
                allocation['budget']*=allocation['quality_factor']
            v['allocation']=allocation
            fill=edge_fill(b.asks,allocation['budget'],m['fee'],maxprice,conservative,minimum_edge)
            v['fill_check']={'budget':allocation['budget'],'fill':fill,'max_price':maxprice,'minimum_shares':m['minsize']}
            if fill['qty']<max(1,m['minsize']) or fill['total']+0.01<max(self.cfg['minimum'],allocation.get('minimum_meaningful',0)):
                v['reason']='Ranked candidate insufficient executable size';continue
            block=entry_profitability(fill,self.cfg) if not forward_mode else None
            if block:v['reason']=block;continue
            actual_edge=conservative-fill['total']/fill['qty']
            if actual_edge+1e-12<minimum_edge:v['reason']='Ranked candidate net edge below minimum';continue
            details={'entry_type':v['entry_type'],'strategy':STRATEGY,'policy':self.cfg['paper_policy'],'forward_plan':v.get('forward_plan'),'allocation':allocation,'expected_edge':actual_edge,'prob_up':v['prob'],'baseline_up':v['baseline'],'conservative_probability':v.get('conservative_probability',conservative),'fee_rate':m['fee'],'levels':fill['levels'],'budget':allocation['budget'],'rank':rank,'score':score,'memory':v.get('memory'),'delay_ms':(commit_now-pending['at'])*1000,'context':self.context(m['asset'],commit_now)}
            details['decision']=decision.explain_market(dict(v,action='BUY',reason='Ranked candidate passed fill checks'),self.running)
            if not up.fresh(time.time()) or not down.fresh(time.time()) or m['end']-time.time()<=2:
                v['reason']='Ranked candidate quote expired before commit';continue
            if self.j.enter(self.s,m,side,prob,b.ask,fill,time.time(),details,allow_repeat=True,allow_multiple=True):
                cash-=fill['total'];exposure+=fill['total'];opened.append(dict(asset=m['asset'],side=side,end=m['end'],slug=m['slug'],cost=fill['cost'],fee=fill['fee'],qty=fill['qty'],detail=json.dumps(details)))
                v['reason']='Paper position opened';v['action']='BUY';self.log(f"PAPER ranked #{rank} {m['asset']} {DURATIONS[m['minutes']]} {side} | ${fill['total']:.2f}")
            else:v['reason']='Ranked candidate ledger rejected'
        self.update_path_research(now,opened,prepared)
        for v in self.views:
            self.feed_health.observe(v['slug'],v.get('forecast_status','unavailable'),now)
            v['feed_health']=self.feed_health.report(v['slug'],now)
            self.target_health.observe(v['slug'],'live' if v.get('target') else 'missing',now)
            v['target_health']=self.target_health.report(v['slug'],now)
        self.feed_health.prune({v['slug'] for v in self.views});self.target_health.prune({v['slug'] for v in self.views})
        self.status['Forward utilization']=f'{exposure/equity*100:.1f}% deployed / {self.cfg["forward_exposure_pct"]:g}% maximum; meaningful minimum {self.cfg["forward_min_pct"]:g}%' if equity>0 and forward_mode else 'Inactive'
        self.status['Ranked opportunities']=f'{len(candidates)} confirmed candidates' if advanced else 'Baseline policy (not ranked)'
        self.status['Missing target time']=f"{sum(v['target_health']['degraded_s'] for v in self.views):.1f}s across current markets"
        self.status['Degraded feed time']=f"{sum(v['feed_health']['degraded_s'] for v in self.views):.1f}s across current markets (since observed)"
        self.forecast_cache={k:v for k,v in self.forecast_cache.items() if any(m['slug']==k and m['end']>now for m in self.markets.values())}
        reasons=collections.Counter(v['reason'].split(':')[0] for v in self.views if v['asset'] in assets and v['minutes'] in durations)
        self.status['Entry decisions']=' | '.join(f'{n} {reason}' for reason,n in reasons.most_common(5))
        self.status['Official targets']=f"{sum(v.get('target') is not None for v in self.views)}/{len(self.views)} available | {sum(v.get('target_source')=='Cached official metadata' for v in self.views)} cached official"
        self.status['Prediction coverage']=' | '.join(f'{sum(v.get("forecast_status")==status for v in self.views)} {status}' for status in ('live','partial','last_known','unavailable'))
        self.market_trades=collections.defaultdict(lambda:collections.deque(maxlen=5000),{k:v for k,v in self.market_trades.items() if any(m['slug']==k and m['end']>now for m in self.markets.values())})
        self.pending={k:v for k,v in self.pending.items() if any(m['slug']==k and m['end']>now for m in self.markets.values())}
        active={m['slug'] for m in self.markets.values()}; self.flow_cache={k:v for k,v in getattr(self,'flow_cache',{}).items() if k in active}; self.recorded_predictions={k for k in getattr(self,'recorded_predictions',set()) if k[0]==self.s and k[1] in active}; self.research_ticks={k:v for k,v in getattr(self,'research_ticks',{}).items() if k in active}; self.hist=collections.defaultdict(lambda:collections.deque(maxlen=120),{k:v for k,v in self.hist.items() if k in active}); self.books={k:v for k,v in self.books.items() if k in self.wanted()}
    def update_path_research(self,now,opened,prepared):
        # Diagnostics only: never feed these unvalidated odds into entry/exit sizing.
        if not hasattr(self,'path_recorder'):
            self.path_recorder=pathlab.Recorder(self.j.db);self.path_cache={}
        self.path_recorder.tick(now,self.markets.values(),self.views,self.books,prepared)
        active={v['slug'] for v in self.views}
        self.path_cache={k:x for k,x in self.path_cache.items() if k[0] in active}
        for v in self.views:
            if v.get('forecast_status')!='live' or v.get('fee') is None or not prepared.get(v['asset']) or not v.get('target') or v.get('forecast_trace',{}).get('spot_proxy_probability') is None:
                # Don't show old path probabilities as though they're current.
                for side in ('UP','DOWN'):self.path_cache.pop((v['slug'],side),None)
                continue
            estimates={}
            for side in ('UP','DOWN'):
                b=self.books.get(v['tokens'][side])
                if not b or not b.fresh(now):continue
                key=(v['slug'],side)
                held=[t for t in opened if t['slug']==v['slug'] and t['side']==side and t.get('qty',0)>0]
                qty=sum(t['qty'] for t in held)
                cost=sum(t['cost']+t['fee'] for t in held)/qty if qty else None
                signature=(round(cost,6) if cost is not None else None,round(qty,6), getattr(self,'path_model_generation',0))
                cached=self.path_cache.get(key)
                if cached and cached[1]==signature and now-cached[0]<1.:
                    estimates[side]=cached[2];continue
                p=v['prob'] if side=='UP' else 1-v['prob'];base=v['baseline'] if side=='UP' else 1-v['baseline']
                needed=pathlab.break_even_bid(cost if cost is not None else b.ask+forward.fee(b.ask,v['fee']),v['fee'])
                sim=pathlab.scenario(p,base,b.bid,b.ask,v['fee'],v['remaining'],v['minutes'],prepared[v['asset']],v['target'],side,needed)
                ref=pathlab.estimate(getattr(self,'path_models',{}),v['asset'],v['minutes'],pathlab.current_phase(v['minutes'],v['remaining']),b.bid,p,base,needed-b.bid if needed is not None else None)
                if sim:
                    item={'at':now,'reference_bid':b.bid,'scenario':sim,'historical':ref,'held_qty':qty,'break_even_basis':'Held' if qty else 'New entry','break_even_bid':needed}
                    estimates[side]=item;self.path_cache[key]=(now,signature,item)
            if estimates:v['path_estimates']=estimates
        self.status['Path research']=f'{len(self.path_recorder.active)} live observation windows | diagnostic only'
    def record_decisions(self):
        now=time.time()
        if not hasattr(self,'decision_ticks'): self.decision_ticks={}
        current={}
        heartbeat,_,_=telemetry.profile(self.cfg)
        for v in self.views:
            explanation=decision.explain_market(v,self.running)
            explanation['policy']=self.cfg.get('paper_policy',policy.BASELINE)
            v['decision']=explanation
            key=(self.s,v['slug'])
            reason_key=explanation['reason']
            if reason_key.startswith('Books:'): reason_key='Books: unavailable'
            signature=(explanation['action'],reason_key,explanation['side'],explanation.get('forecast_status'),explanation.get('forecast_source'),
                       tuple((x['trade_id'],x['reason']) for x in explanation['exit_checks']))
            old,at=self.decision_ticks.get(key,(None,0))
            if (signature!=old and (heartbeat==5 or now-at>=2 or old is None)) or now-at>=heartbeat or explanation['action'] in ('BUY','SELL','PARTIAL_SELL'):
                payload=explanation if heartbeat==5 or explanation['action'] in ('BUY','SELL','PARTIAL_SELL') else telemetry.compact_decision(explanation)
                if self.audit.submit(self.s,'DECISION',v['slug'],now,payload):
                    old,at=signature,now
            current[key]=(old,at)
        self.decision_ticks=current
        self.status['Decision audit']=self.audit.status()
        if now-getattr(self,'storage_status_at',0)>=30:
            self.storage_status_at=now
            try:self.status['Storage']=storage.summary(self.path)+' | '+self.cfg.get('logging_profile','Balanced')
            except OSError as exc:self.status['Storage']=str(exc)

    def log_history(self,now,trades):
        if not hasattr(self,'history_tick'): self.history_tick={}
        if now-self.history_tick.get(self.s,0)<5: return
        self.history_tick[self.s]=now
        if not hasattr(self,'snapshot_ticks'): self.snapshot_ticks={}
        active={v['slug'] for v in self.views}
        self.snapshot_ticks={k:t for k,t in self.snapshot_ticks.items() if k[0]==self.s and k[1] in active}
        signals=None
        _,intervals,depth_levels=telemetry.profile(self.cfg)
        with self.j.db:
            for v in self.views:
                if v['asset'] not in self.cfg['assets'] or v['minutes'] not in self.cfg['durations']: continue
                up=self.books.get(v['tokens']['UP']); down=self.books.get(v['tokens']['DOWN'])
                key=(self.s,v['slug']); interval=intervals[{5:0,15:1,60:2}[v['minutes']]]
                if now-self.snapshot_ticks.get(key,float('-inf'))<interval: continue
                self.snapshot_ticks[key]=now
                if signals is None: signals=self.context(v['asset'],now)['signals']
                f=flow_summary(self.market_trades[v['slug']],now,v['start'])
                data={k:v.get(k) for k in ('remaining','spot','target','target_source','target_observed','prob','baseline','mode','side','edge','fee','display_prob','forecast_status','forecast_source','forecast_at','reason','action','entry_type','threshold','allocation','fill_check','memory','profile','opportunity_rank','opportunity_score','conservative_probability','value_checks','feed_health','target_health','forward_plan','forward_plans')}
                if self.cfg.get('logging_profile')=='Research':data['path_estimates']=v.get('path_estimates')
                data.update(accept=v.get('accept',True),minsize=v.get('minsize',1),action=v.get('decision',{}).get('action',data.get('action'))); data['features']=v.get('features'); data['depth']={side:{'bids':sorted(b.bids.items(),reverse=True)[:depth_levels],'asks':sorted(b.asks.items())[:depth_levels]} for side,b in [('UP',up),('DOWN',down)] if b} if up and down and depth_levels else None
                data.update(logging_profile=self.cfg.get('logging_profile','Balanced'),context={'signals':signals},strategy=STRATEGY,running=self.running,flow=f,books_fresh=bool(up and down and up.fresh(now) and down.fresh(now)))
                for name,b in [('up',up),('down',down)]:
                    data.update({name+'_bid':b.bid if b else None,name+'_ask':b.ask if b else None,name+'_age':now-b.ts if b else None,name+'_fresh':bool(b and b.fresh(now))})
                self.j.history(self.s,v,now,'SAMPLE',data)
            for m in self.j.rows("SELECT session,slug,asset,minutes,end FROM history_markets WHERE session=? AND end<=? AND expired=0 AND settled=0",(self.s,now)):
                self.j.history(self.s,m,now,'EXPIRED',{})
    def historical_stats(self,now):
        cache=getattr(self,'history_stats',{})
        if hasattr(self,'stats_executor'):
            future=self.stats_future
            if future is not None and future.done():
                self.stats_future=None
                try:
                    result=future.result()
                    if result['session_id']==self.s:self.history_stats=cache=result
                except Exception as exc:self.status['Historical analytics']=str(exc)[:140]
            if self.stats_future is None and (cache.get('session_id')!=self.s or now-cache.get('stats_at',0)>=10):
                if now-getattr(self,'stats_request_at',0)>=1 or getattr(self,'stats_request_session',None)!=self.s:
                    self.stats_request_at=now;self.stats_request_session=self.s
                    refresh_paths=now-getattr(self,'paths_requested_at',0)>=60 or not hasattr(self,'path_models')
                    if refresh_paths:self.paths_requested_at=now
                    self.stats_future=self.stats_executor.submit(performance.collect,self.path,self.s,refresh_paths)
        elif cache.get('session_id')!=self.s or now-cache.get('stats_at',0)>=10:
            self.history_stats=cache=performance.collect(self.path,self.s)
        return cache if cache.get('session_id')==self.s else {}
    def publish(self):
        now=time.time(); s=self.j.rows('SELECT * FROM sessions WHERE id=?',(self.s,))[0]
        # Refresh history rows only on ledger change or periodic rollover, not each price tick.
        key=(self.s,self.j.revision)
        if key!=getattr(self,'published_ledger_key',None) or now-getattr(self,'published_ledger_at',0)>=1:
            self.published_ledger_key=key;self.published_ledger_at=now
            self.published_trades=self.j.rows('SELECT rowid AS trade_id,* FROM trades WHERE rowid IN (SELECT rowid FROM trades WHERE session=? AND outcome IS NULL UNION SELECT rowid FROM trades WHERE session=? AND end>? UNION SELECT rowid FROM (SELECT rowid FROM trades WHERE session=? ORDER BY at DESC LIMIT 250)) ORDER BY at DESC',(self.s,self.s,now,self.s))
            self.published_sessions=self.j.rows('SELECT id,created,initial,cash FROM sessions ORDER BY id DESC')
            self.published_pnl=self.j.db.execute('SELECT coalesce(sum(pnl),0) FROM trades WHERE session=?',(self.s,)).fetchone()[0]
        trades=self.published_trades
        self.log_history(now,trades)
        stats=self.historical_stats(now)
        if stats.get('legacy_weights') is not None:self.calibration_weights=stats['legacy_weights']
        if 'path_models' in stats and stats.get('stats_at')!=getattr(self,'path_model_generation',None):
            self.path_models=stats['path_models'];self.path_summary=stats['path_summary'];self.path_model_generation=stats.get('stats_at')
        if stats.get('profiles') is not None:self.adaptive_profiles={(r['asset'],r['minutes']):r for r in stats['profiles']}
        self.status['Historical analytics']='Updated in background' if stats else 'Loading asynchronously'
        if getattr(self,'equity_cache_session',None)!=self.s or now-getattr(self,'equity_cache_at',0)>=5:
            self.equity_cache_session=self.s;self.equity_cache_at=now
            self.equity_cache=self.j.rows('SELECT * FROM (SELECT at,value FROM equity WHERE session=? ORDER BY at DESC LIMIT 720) ORDER BY at',(self.s,))
        marks={}
        market_by_slug={m['slug']:m for m in self.markets.values()}
        for t in trades:
            if t['outcome'] is not None: continue
            m=market_by_slug.get(t['slug']); b=self.books.get(m['tokens'][t['side']]) if m else None
            marks[t['trade_id']]=b.bid if b and b.sellable(now) and t['end']>now else None
        equity=s['cash']+sum(t['qty']*marks[t['trade_id']] if marks[t['trade_id']] is not None else t['cost'] for t in trades if t['outcome'] is None)
        exposure=sum(t['cost']+t['fee'] for t in trades if t['outcome'] is None)
        pnl=self.published_pnl
        perf=[]
        for key in list(ASSETS)+list(DURATIONS):
            group=stats.get('perf_assets' if isinstance(key,str) else 'perf_durations',{})
            perf.append(dict(label=DURATIONS.get(key,key),**group.get(key,dict(n=0,wins=0,pnl=0,fees=0))))
        self.state=dict(path_summary=getattr(self,'path_summary',[]),profiles=stats.get('profiles',[]),strategy_breakdown=stats.get('strategy_breakdown',[]),opportunities=stats.get('opportunities',[]),usage=stats.get('usage',{}),validation=stats.get('validation',[]),reviews=stats.get('reviews',[]),research=stats.get('research',[]),research_diagnostics=stats.get('research_diagnostics',{}),
            running=self.running,session=s,config=dict(self.cfg),markets=self.views,equity=equity,estimated=any(v is None for v in marks.values()),marks=marks,trades=trades,
            settled=stats.get('settled',0),wins=stats.get('wins',0),pnl=pnl,fees=stats.get('fees',0),exposure=exposure,perf=perf,calibration=stats.get('calibration',[]),
            pred_n=stats.get('pred_n',0),brier=stats.get('brier'),baseline_brier=stats.get('baseline_brier'),leaders=list(self.leaders),activity=list(self.activity),tape=list(self.tape),
            status=dict(self.status),logs=list(self.logs),equity_history=self.equity_cache,sessions=self.published_sessions,lastws=self.lastws,lastspot=self.lastspot,stats_at=stats.get('stats_at'))
