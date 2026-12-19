"""Opt-in paper policy experiments. No real-world execution or fitted parameters."""
BASELINE='5.1 baseline'
VALUE='Value aware (experimental)'
ADAPTIVE='Adaptive decision (experimental)'
from forward import LABEL as FORWARD
POLICIES=(BASELINE,VALUE,ADAPTIVE,FORWARD)

def reentry_gate(closed,side,prob,price,edge,now,minutes):
    """Separate purchases from split lots; insist on a materially changed signal."""
    full=[(t,d) for t,d in closed if not d.get('partial')]
    if not full: return None,.01
    threshold=.03
    if len(full)>=2:return 'Adaptive re-entry limit',threshold
    last,d=max(full,key=lambda x:x[1].get('exit',{}).get('at',0))
    loss=sum(float(t.get('pnl') or 0) for t,_ in closed)<0
    threshold=.04 if loss else .03
    if now-d.get('exit',{}).get('at',0)<{5:30,15:60,60:120}.get(minutes,60):
        return 'Adaptive re-entry cooldown',threshold
    if edge<threshold:return 'Adaptive re-entry needs stronger net edge',threshold
    if side==last['side']:
        oldprob=last.get('prob')
        oldprice=(last['cost']+last['fee'])/last['qty'] if last['qty'] else 1.
        improved=(oldprob is not None and prob>=oldprob+.03) or price<=oldprice-.03
        if not improved:return 'Adaptive re-entry needs changed signal',threshold
    elif prob<.60:
        return 'Adaptive reversal needs stronger conviction',threshold
    return None,threshold

def confidence_sale_allowed(sale,prob,qty):
    """Require net sale value near or above estimated hold value.
    A 1-cent/share uncertainty allowance is predeclared, not optimized.
    """
    return prob is not None and sale['complete'] and sale['net']>=qty*max(0.,prob-.01)
