"""5.4 paper-only forward-value experiments. No calibrated price-path claims.

A fixed-horizon scenario estimate, not a first-passage/target-hit model.
Each equally weighted normal quantile is mapped through a spot proxy and
anchored to the current contract midpoint. Costs are estimated conservatively.
"""
import math
from statistics import NormalDist

LABEL='Forward intelligence (experimental)'
QUANTILES=tuple(NormalDist().inv_cdf((i+.5)/9) for i in range(9))
def clamp(v,lo,hi):return max(lo,min(hi,v))
def cdf(x):return .5*(1+math.erf(x/math.sqrt(2)))
def fee(price,rate):return rate*price*(1-price)
def plan(prob,base,bid,ask,rate,remaining,minutes,spot_inputs,target,side):
    if not spot_inputs or not target or remaining<=2 or not all(isinstance(x,(int,float)) and math.isfinite(x) for x in (prob,base,bid,ask,rate,remaining,target,*spot_inputs)):
        return None
    if not (0<bid<ask<1 and 0<=prob<=1 and 0<=base<=1 and 0<=rate<=1 and target>0):return None
    price,sigma,mean=spot_inputs
    if price<=0 or sigma<=0 or side not in ('UP','DOWN'):return None
    direction=1 if side=='UP' else -1
    horizon=min({5:45,15:90,60:180}.get(minutes,60),remaining*.5)
    horizon=max(1.,horizon)
    sigma=max(.00012,sigma)
    z=direction*math.log(price/target)
    drift=direction*clamp(mean,-sigma*.5,sigma*.5)*min(horizon,30)*.35
    current=cdf(z/math.sqrt(sigma*sigma*(remaining+30)+.0005**2))
    # Shrink settlement and quote estimates toward observed prices. Don't
    # confuse the modeled contract midpoint with an executable bid.
    settlement=clamp(base+.65*(prob-base),.01,.99)
    midpoint=(bid+ask)/2
    anchor=midpoint+.5*(settlement-base)
    haircut=max(.005,(ask-bid)/2)+.005
    quotes=[]
    for q in QUANTILES:
        future=cdf((z+drift+q*sigma*math.sqrt(horizon))/math.sqrt(sigma*sigma*(max(1,remaining-horizon)+30)+.0005**2))
        gross=clamp(anchor+.65*(future-current)-haircut,.001,.999)
        quotes.append(gross)
    net=[x-fee(x,rate) for x in quotes]; cost=ask+fee(ask,rate)
    expected=sum(net)/len(net)
    targets=[{'price':round(x,3),'probability_at_horizon':sum(v>=x for v in quotes)/len(quotes)} for x in sorted(set(clamp(round(ask+d,3),.001,.999) for d in (.03,.05,.10,.20)))]
    continuation=max(settlement,expected) if remaining>15 else settlement
    return {'horizon_s':horizon,'expected_future_net':expected,'settlement_probability':settlement,'continuation_value':continuation,
            'low_bid':quotes[1],'median_bid':quotes[4],'high_bid':quotes[-2],'targets':targets,'entry_cost_per_share':cost,
            'horizon_edge':expected-cost,'settlement_edge':settlement-cost,'edge':continuation-cost,
            'downside_at_horizon':sum(v<cost for v in net)/len(net),'entry_thesis':'review-horizon value' if expected>settlement and remaining>15 else 'settlement value','model':'Unvalidated fixed-horizon spot scenarios'}
def allocation(cash,equity,exposure,asset_exposure,side_exposure,plan,cfg):
    # Only a single quality tier; no multiplicative shrinking of budgets.
    # Target is a desired base allocation, not a promise to deploy funds.
    target=cfg['paper_target_pct']/100
    port=cfg.get('forward_exposure_pct',30.)/100
    minimum=equity*cfg.get('forward_min_pct',1.)/100
    edge=plan['edge'] if plan else 0.
    multiple=2.5 if edge>=.08 else 1.5 if edge>=.04 else 1.
    requested=equity*min(.05,target*multiple)
    cap=max(0,min(cash,cash*cfg['risk']/100,equity*port-exposure,equity*.10-asset_exposure,equity*.18-side_exposure))
    budget=min(cap,requested) if edge>=cfg['paper_min_edge_pp']/100 else 0.
    if budget<minimum:budget=0.
    return {'mode':'Forward allocation','target_pct':cfg['paper_target_pct'],'requested':requested,'budget':budget,'cash':cash,
            'position_cap':cash*cfg['risk']/100,'exposure_remaining':max(0,equity*port-exposure),'asset_remaining':max(0,equity*.10-asset_exposure),
            'direction_remaining':max(0,equity*.18-side_exposure),'minimum_meaningful':minimum,'quality_tier':multiple}
def exit_decision(position,sale,plan,now):
    if not sale['complete'] or position['qty']<=0 or not plan:return None,{'reason':'Hold: missing forward model or complete fresh bid'}
    qty=position['qty']; net=sale['net']/qty; left=position['end']-now
    cont=plan['continuation_value']; advantage=net-cont
    evidence={'sale_per_share':net,'continuation_per_share':cont,'settlement_probability':plan['settlement_probability'],'expected_future_net':plan['expected_future_net'],'horizon_s':plan['horizon_s'],'advantage':advantage}
    # A larger uncertainty margin early; no percentage loss/profit trigger.
    margin=.005 if left<=30 else .015
    if advantage>=margin:
        reason='Forward exit: sale exceeds continuation value'
    elif left<=10 and net>=cont-.003:
        reason='Forward exit: near-expiry executable value'
    else:
        reason=None
    evidence['reason']=reason or 'Hold: continuation value not beaten'
    return reason,evidence

def settlement_batch(active,held,retry,limit=12):
    """Prioritize positions without starving expired historical forecasts."""
    order=lambda k:(retry.get(k,0),k)
    priority=sorted(active & held,key=order)
    background=sorted(active-held,key=order)
    reserve=min(4,len(background))
    batch=priority[:limit-reserve]+background[:reserve]
    remaining=sorted(active-set(batch),key=order)
    return batch+remaining[:max(0,limit-len(batch))]
