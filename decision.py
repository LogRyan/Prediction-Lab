"""Pure forecasting and decision diagnostics. No execution or network side effects."""
import math, statistics

def spot_inputs(spot,now):
    """Shared per-asset inputs for every duration in a single evaluation."""
    samples=[(t,p) for t,p in spot if now-125<=t<=now and math.isfinite(p) and p>0]
    if not samples or now-samples[-1][0]>3:return None
    vals=[];idx=0
    for t in range(int(now)-119,int(now)+1):
        while idx+1<len(samples) and samples[idx+1][0]<=t:idx+=1
        vals.append(samples[idx][1] if 0<=t-samples[idx][0]<=5 else None)
    changes=[math.log(vals[i]/vals[i-5]) for i in range(5,len(vals),5) if vals[i] and vals[i-5]]
    if len(changes)<6 or not vals[-1]:return None
    return vals[-1],max(.00012,statistics.pstdev(changes)/math.sqrt(5)),statistics.mean(changes)/5

_UNSET=object()
def spot_probability(spot,market,now,inputs=_UNSET):
    """Same spot model with reusable per-asset preparation."""
    target=market.get('target')
    if not target or target<=0:return None
    values=spot_inputs(spot,now) if inputs is _UNSET else inputs
    if values is None:return None
    price,sigma,mean=values;left=max(1,market['end']-now)
    drift=max(-sigma,min(sigma,mean))*min(left,30)*.35
    z=(math.log(price/target)+drift)/math.sqrt(sigma*sigma*(left+30)+.0005**2)
    return .5*(1+math.erf(z/math.sqrt(2)))

def forecast(up,down,history,spot,market,now,flow=None,trace=None,spot_prepared=_UNSET):
    base=((up.bid+up.ask)/2+1-(down.bid+down.ask)/2)/2
    if not history or now-history[-1][0]>=1: history.append((now,base))
    old=next((v for t,v in history if t>=now-30),base)
    momentum=max(-.12,min(.12,(base-old)*.6))
    f=flow if isinstance(flow,dict) else {}
    reliability=min(1,f.get('count',0)/12)*min(1,f.get('volume',0)/500)
    pressure=reliability*(.07*f.get('pressure',0)+.05*f.get('large_pressure',0))
    proxy=spot_probability(spot,market,now,spot_prepared)
    p=(.65*base+.35*proxy if proxy is not None else base)+momentum+pressure
    clipped=max(.01,min(.99,p))
    if trace is not None:
        trace.update(midpoint=base, spot_proxy_probability=proxy, contributions={
            'Spot probability blend': .35*(proxy-base) if proxy is not None else 0.,
            'Contract momentum': momentum, 'Executed trade flow': pressure,
            'Probability bounds': clipped-p}, raw_forecast=clipped)
    return clipped,base,('Market + spot + flow' if proxy is not None else 'Market momentum + flow')


def display_prediction(up,down,spot,market,now,last=None,spot_prepared=_UNSET):
    """Monitoring only: no stale executable quotes or invented probabilities."""
    spot_p=spot_probability(spot,market,now,spot_prepared)
    mids=[]
    for book,complement in ((up,False),(down,True)):
        if book and book.fresh(now):
            mid=(book.bid+book.ask)/2
            if math.isfinite(mid) and 0<=mid<=1:
                mids.append((1-mid if complement else mid,book.ts))
    if mids:
        base=sum(p for p,t in mids)/len(mids)
        p=.65*base+.35*spot_p if spot_p is not None else base
        times=[t for p,t in mids]
        if spot_p is not None: times.append(spot[-1][0])
        return dict(display_prob=max(.01,min(.99,p)),forecast_status='partial',forecast_source='One outcome + spot' if spot_p is not None else 'One outcome midpoint',forecast_at=min(now,*times))
    # Even when neither outcome is two-sided, complementary fresh quotes can
    # constrain UP's price. Never use this indicative interval for execution.
    lower=[]; upper=[]
    for book,complement in ((up,False),(down,True)):
        if not book or not book.current(now): continue
        for quote,low in ((book.bid,not complement),(book.ask,complement)):
            if quote is not None and math.isfinite(quote) and 0<quote<1:
                (lower if low else upper).append((1-quote if complement else quote,book.ts))
    if lower and upper:
        lo,lt=max(lower); hi,ht=min(upper)
        if 0<=hi-lo<=.20:
            base=(lo+hi)/2; p=.65*base+.35*spot_p if spot_p is not None else base
            at=min(lt,ht,spot[-1][0]) if spot_p is not None else min(lt,ht)
            return dict(display_prob=max(.01,min(.99,p)),forecast_status='partial',
                        forecast_source='Complementary quote interval',forecast_at=at)
    if spot_p is not None:
        return dict(display_prob=max(.01,min(.99,spot_p)),forecast_status='partial',forecast_source='Spot proxy only',forecast_at=min(now,spot[-1][0]))
    if last is not None:
        return dict(display_prob=last['display_prob'],forecast_status='last_known',forecast_source=last['forecast_source'],forecast_at=last['forecast_at'])
    return dict(display_prob=None,forecast_status='unavailable',forecast_source='No fresh forecast inputs',forecast_at=None)

def adjust_trace(trace, before, after, name):
    trace['contributions'][name] = after-before

def action_for(reason):
    if reason == 'Paper position opened': return 'BUY'
    if reason == 'Checking delayed fill': return 'WAIT'
    if reason.startswith('Holding position'): return 'HOLD'
    return 'SKIP'

def explain_market(view, running):
    """A factual projection of the actual policy result, not a generated rationale."""
    reason=view.get('reason','Unknown')
    return {
        'action':view.get('action',action_for(reason)), 'reason':reason,
        'running':running, 'side':view.get('side'), 'prob_up':view.get('prob'),
        'display_prob_up':view.get('display_prob'), 'forecast_status':view.get('forecast_status'),
        'forecast_source':view.get('forecast_source'), 'forecast_at':view.get('forecast_at'),
        'baseline_up':view.get('baseline'), 'candidate_probability':view.get('candidate_prob'),
        'edge_per_share':view.get('edge'), 'spread':view.get('spread'),
        'book_age_s':view.get('age'), 'remaining_s':view.get('remaining'),
        'target':view.get('target'), 'target_source':view.get('target_source'), 'target_observed':view.get('target_observed'), 'entry_type':view.get('entry_type'), 'threshold':view.get('threshold'), 'spot_proxy':view.get('spot'),
        'up_ask':view.get('up'), 'down_ask':view.get('down'),
        'fee_rate':view.get('fee'), 'choices':view.get('choices',{}),
        'forecast_trace':view.get('forecast_trace',{}), 'features':view.get('features'),
        'flow':view.get('flow'),
        'allocation':view.get('allocation'),
        'fill_check':view.get('fill_check'),
        'exit_checks':view.get('exit_checks',[]), 'value_checks':view.get('value_checks',[]), 'memory':view.get('memory'), 'opportunity_rank':view.get('opportunity_rank'), 'opportunity_score':view.get('opportunity_score'), 'conservative_probability':view.get('conservative_probability'), 'feed_health':view.get('feed_health'), 'target_health':view.get('target_health'), 'profile':view.get('profile'), 'forward_plan':view.get('forward_plan'), 'forward_plans':view.get('forward_plans'),
    }

def exit_check(position, sale, cost, prob, peak, signal, change, reason):
    return {'trade_id':position.get('trade_id'), 'side':position['side'],
            'action':'SELL_CANDIDATE' if reason else 'HOLD',
            'reason':reason or 'No exit rule triggered',
            'complete_liquidity':sale['complete'], 'sale_net':sale['net'],
            'cost':cost, 'hold_value':prob*position['qty'] if prob is not None else None,
            'probability':prob, 'peak_profit':peak, 'spot_signal':signal,
            'contract_change':change}

def entry_status(enabled, holding, closed_count, cooldown, observing, edge, running, accepting, guard, cash):
    """Same priority order as the 4.19.3 entry gate, independently testable."""
    checks=((not enabled,'Disabled'),(holding,'Holding position'),
            (closed_count>=4,'Re-entry limit'),(closed_count and cooldown,'Re-entry cooldown'),
            (observing,'Observing market'),(closed_count and edge<=0,'Waiting for re-entry edge'),
            (not running,'Paused'),(not accepting,'Market not accepting'),
            (bool(guard),guard),(cash<1,'Insufficient funds'))
    return next((reason for blocked,reason in checks if blocked),'Checking delayed fill')
