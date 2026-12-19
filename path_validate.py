"""Inspect dense path research or older sparse exports; no execution replay."""
import argparse, collections, json, sqlite3, statistics
from pathlib import Path
import pathlab
from forward_validate import csv_data, fresh

def sparse_summary(rows):
    markets=collections.defaultdict(list)
    for r in rows:
        if fresh(r['payload']):markets[r['slug']].append(r)
    groups=collections.defaultdict(lambda: {'markets':set(),'anchors':0,'observed':0,'hits':[0]*4,'down5':0,'gaps':[],'last':[]})
    for slug,rs in markets.items():
        rs.sort(key=lambda r:r['at']);end=rs[0]['end'];minutes=rs[0]['minutes']
        if minutes not in pathlab.HORIZONS:continue
        half=end-minutes*30
        candidates=[r for r in rs if abs(r['at']-half)<=minutes*6 and r['at']+pathlab.HORIZONS[minutes]<end]
        if not candidates:continue
        anchor=min(candidates,key=lambda r:abs(r['at']-half));start=anchor['at'];deadline=start+pathlab.HORIZONS[minutes]
        subsequent=[r for r in rs if start<r['at']<=deadline]
        g=groups[minutes];g['markets'].add(slug)
        for side in ('up','down'):
            g['anchors']+=1
            if not subsequent:continue
            g['observed']+=1;bid=anchor['payload'][side+'_bid'];deltas=[r['payload'][side+'_bid']-bid for r in subsequent]
            times=[start]+[r['at'] for r in subsequent]
            g['gaps'].extend(b-a for a,b in zip(times,times[1:]));g['last'].append(deadline-times[-1])
            for i,d in enumerate(pathlab.DELTAS):g['hits'][i]+=max(deltas)>=d-1e-9
            g['down5']+=min(deltas)<=-.05+1e-9
    return [dict(minutes=m,horizon_s=pathlab.HORIZONS[m],markets=len(g['markets']),side_anchors=g['anchors'],side_anchors_with_followup=g['observed'],
        observed_hit_counts=dict(zip(map(str,pathlab.DELTAS),g['hits'])),observed_down5_count=g['down5'],
        median_sample_gap_s=statistics.median(g['gaps']) if g['gaps'] else None,median_unobserved_tail_s=statistics.median(g['last']) if g['last'] else None)
        for m,g in sorted(groups.items())]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('path');p.add_argument('session',nargs='?');a=p.parse_args()
    if a.path.lower().endswith('.csv'):
        if a.session is None:p.error('Specify the session ID for CSV.')
        output={'warning':'Sparse observed hits only; missing interval observations are not negative labels. Counts are not calibrated hit probabilities or fills.','groups':sparse_summary(csv_data(a.path,a.session))}
    else:
        db=sqlite3.connect(Path(a.path).resolve().as_uri()+'?mode=ro',uri=True)
        try:
            _,summary=pathlab.build(pathlab.load(db)) if db.execute("SELECT 1 FROM sqlite_master WHERE name='bid_path_windows'").fetchone() else ({},[])
        finally:db.close()
        output={'scope':'All wallets, newest 36000 windows, complete windows only in validation, no automatic promotion','groups':summary}
    print(json.dumps(output,indent=2))
if __name__=='__main__':main()
