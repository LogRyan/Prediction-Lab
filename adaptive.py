"""Opt-in paper decision primitives. Parameters are predeclared experiments."""
import math

def market_memory(rows):
    """Use durable ledger lots, deduplicating partial sale children."""
    import json
    lots=[(r,json.loads(r.get('detail') or '{}')) for r in rows]
    sales=[(r,d) for r,d in lots if r.get('outcome')=='SOLD']
    completed=[(r,d) for r,d in sales if not d.get('partial')]
    last=max(completed,key=lambda x:x[1].get('exit',{}).get('at',0),default=None)
    return {'purchases':sum(not d.get('partial') for r,d in lots),
            'closed_purchases':len(completed),'realized':sum(float(r.get('pnl') or 0) for r,d in lots),
            'last_exit':last[1].get('exit',{}).get('reason') if last else None,
            'last_side':last[0].get('side') if last else None,
            'last_exit_at':last[1].get('exit',{}).get('at',0) if last else None,
            'last_probability':last[0].get('prob') if last else None,
            'last_cost_per_share':(last[0]['cost']+last[0]['fee'])/last[0]['qty'] if last and last[0].get('qty') else None,
            'last_sale_net':last[1].get('exit',{}).get('net') if last else None}

def conservative_probability(prob,base,weight=.85):
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and 0<=x<=1 for x in (prob,base)):
        return None
    return max(.01,min(.99,base+(prob-base)*weight))

def exit_value(position,sale,cost,prob,base,peak,spot,change,now,trigger=None):
    """Compare actual net proceeds with a conservative settlement estimate.
    Preserve a deep-loss risk ceiling and only evaluate full fresh observations.
    """
    if not sale['complete'] or cost<=0 or position['qty']<=0:return None,{'reason':'Incomplete executable sale'}
    p=conservative_probability(prob,base)
    if p is None:return None,{'reason':'No fresh model'}
    net=sale['net']; hold=p*position['qty']; gain=net-cost
    left=max(0,position['end']-now); margin=position['qty']*(.01 if left>30 else .005)
    evidence={'net_sale':net,'estimated_hold':hold,'advantage':net-hold,'probability':p,'margin':margin,'trigger':trigger}
    age=now-position['at']; minimum={5:25,15:45,60:90}.get(position['minutes'],45)
    if age>=minimum and gain/cost<=-.55 and (spot<-.35 or change<-.04):
        evidence['reason']='Adaptive protective loss ceiling'
        return evidence['reason'],evidence
    if net>=hold+margin and (gain>=0 or age>=minimum):
        evidence['reason']='Adaptive value sale exceeds hold'
        return evidence['reason'],evidence
    # Protect a substantial prior gain if modeled value is close to executable proceeds.
    if trigger and net>=hold-margin and (gain>=0 or age>=minimum):
        evidence['reason']='Adaptive near-value exit: '+trigger
        return evidence['reason'],evidence
    evidence['reason']='Hold: settlement estimate exceeds sale or margin not met'
    return None,evidence

def rank(prob,base,price,spread,available,remaining,duration,asset_exposure,equity):
    """Rank by conservative net opportunity, liquidity, time and concentration."""
    p=conservative_probability(prob,base)
    if p is None or not 0<price<1 or equity<=0:return 0.
    edge=max(0,p-price)
    return edge*max(0,1-spread/.10)*min(1,max(0,available)/100)*min(1,max(0,remaining)/(duration*15))*max(.1,1-asset_exposure/max(1,equity*.08))

def size_factor(score,profile=None):
    # Never scale above the user's configured budget. Small or unvalidated samples
    # do not increase allocation; validated candidate quality is reported separately.
    if score<=0:return 0.
    factor=max(.25,min(1.,score/.04))
    # Forward-only shrinkage from sufficiently populated chronological diagnostics.
    # Never use a candidate's fitted weight to change live forecasts.
    if profile and profile.get('fit',0)>=40 and profile.get('holdout',0)>=20 and profile.get('model') is not None and profile.get('market') is not None and profile['model']>profile['market']+.005:
        factor*=.75
    return factor

def metadata_interval(now,start,end,has_target,failures):
    """Fast bounded retries around a rollover; back off on failed requests."""
    interval=8 if has_target else (1.5 if now-start<45 else 3)
    if failures: interval=max(interval,min(16,2**min(4,failures)))
    return max(.25,min(interval,max(.25,end-now+.05)))

class FeedHealth:
    def __init__(self):self.states={}
    def observe(self,key,status,now):
        old=self.states.get(key)
        if old is None:self.states[key]=[status,now,0,0.]
        elif old[0]!=status:
            if old[0]!='live':old[3]+=max(0,now-old[1])
            old[2]+=1
            old[0]=status;old[1]=now
        return self.states[key]
    def report(self,key,now):
        state,since,changes,total=self.states[key]
        return {'state':state,'state_age':max(0,now-since),'transitions':changes,
                'degraded_s':total+(max(0,now-since) if state!='live' else 0)}
    def prune(self,keys):self.states={k:v for k,v in self.states.items() if k in keys}
