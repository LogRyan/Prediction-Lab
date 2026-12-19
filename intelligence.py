"""Causal spot features and conservative probability adjustment."""
import math, statistics

def features(candles, spot, now, target=None, left=0):
    c=[p for t,p in candles if t<=now and p>0]; s=[(t,p) for t,p in spot if now-300<=t<=now and p>0]
    def ema(n):
        if len(c)<n:return None
        v=c[0]; a=2/(n+1)
        for p in c[1:]:v+=a*(p-v)
        return v
    es={str(n):ema(n) for n in (9,21,50,200)}
    dif=[b-a for a,b in zip(c[-15:-1],c[-14:])] if len(c)>=15 else []
    rsi=None
    if dif:
        u=sum(max(0,x) for x in dif); d=sum(max(0,-x) for x in dif); rsi=100*u/(u+d) if u+d else 50
    moves=[math.log(c[-1]/c[-1-n]) for n in (3,12,48,288) if len(c)>n]
    trend=sum(moves)/len(moves) if moves else 0
    sampled={int(t//5):p for t,p in s}; keys=sorted(sampled); changes=[math.log(sampled[b]/sampled[a]) for a,b in zip(keys,keys[1:]) if b-a==1]
    sigma=statistics.pstdev(changes)/math.sqrt(5) if len(changes)>=6 else None
    distance=math.log(s[-1][1]/target) if s and target and target>0 and now-s[-1][0]<=5 else None
    z=distance/(max(sigma,.00012)*math.sqrt(max(1,left))) if distance is not None and sigma is not None else None
    regime='sideways' if abs(trend)<.001 else 'bullish' if trend>0 else 'bearish'
    return dict(ema=es,rsi=rsi,macd=(ema(12)-ema(26)) if len(c)>=26 else None,trend=trend,regime=regime,sigma=sigma,target_z=z,support=min(c[-48:]) if c else None,resistance=max(c[-48:]) if c else None)

def adjust(p,base,f,weight=.55):
    bias=max(-.025,min(.025,f['trend']*2))
    return max(.01,min(.99,base+weight*(p-base)+bias))

def volume_features(rows,now):
    rows=[(p,v) for t,p,v in rows if t<=now and p>0 and v>=0][-24:]
    total=sum(v for p,v in rows)
    prior=sum(v for p,v in rows[:-1])/max(1,len(rows)-1)
    return {'vwap':sum(p*v for p,v in rows)/total if total else None,'relative_volume':rows[-1][1]/prior if prior and len(rows)>1 else None}
