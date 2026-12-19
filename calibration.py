"""Conservative model weighting based on previously resolved forecasts."""
def weights(rows):
    groups={}
    for r in rows:
        if r['outcome'] not in ('UP','DOWN'):continue
        y=float(r['outcome']=='UP'); key=r['minutes']; g=groups.setdefault(key,[0,0.,0.]);g[0]+=1;g[1]+=(r['prob']-y)**2;g[2]+=(r['baseline']-y)**2
    return {k: max(.10,min(1.,1.-max(0.,(a-b)/n)*20*n/(n+50))) for k,(n,a,b) in groups.items() if n>=30}
