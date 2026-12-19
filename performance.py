"""Read-only historical analytics, isolated from the live trading event loop."""
import sqlite3, time
import learning, research, calibration, pathlab

def collect(path,session,refresh_paths=True):
    db=sqlite3.connect(path,timeout=5);db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        fee="fee+coalesce(json_extract(detail,'$.exit.fee'),0)"
        stats=db.execute(f'SELECT count(CASE WHEN outcome IS NOT NULL THEN 1 END),coalesce(sum(pnl>0),0),coalesce(sum({fee}),0) FROM trades WHERE session=?',(session,)).fetchone()
        by_asset=db.execute(f'SELECT asset,count(*),sum(pnl>0),coalesce(sum(pnl),0),coalesce(sum({fee}),0) FROM trades WHERE session=? AND outcome IS NOT NULL GROUP BY asset',(session,)).fetchall()
        by_duration=db.execute(f'SELECT minutes,count(*),sum(pnl>0),coalesce(sum(pnl),0),coalesce(sum({fee}),0) FROM trades WHERE session=? AND outcome IS NOT NULL GROUP BY minutes',(session,)).fetchall()
        n,brier,base=db.execute("SELECT count(*),avg((prob-(outcome='UP'))*(prob-(outcome='UP'))),avg((baseline-(outcome='UP'))*(baseline-(outcome='UP'))) FROM predictions WHERE session=? AND outcome IS NOT NULL",(session,)).fetchone()
        buckets={r[0]:r[1:] for r in db.execute("SELECT min(4,cast(prob*5 AS INTEGER)),count(*),avg(prob),avg(outcome='UP') FROM predictions WHERE session=? AND outcome IS NOT NULL GROUP BY 1",(session,))}
        def group(rows):return {r[0]:dict(n=r[1],wins=r[2] or 0,pnl=r[3],fees=r[4]) for r in rows}
        rows=[dict(r) for r in db.execute("SELECT slug,asset,minutes,at,end,prob,baseline,outcome FROM predictions WHERE end<? AND outcome IN ('UP','DOWN') ORDER BY end DESC LIMIT 12000",(time.time(),))]
        path_stats={}
        if refresh_paths and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bid_path_windows'").fetchone():
            models,summary=pathlab.build(pathlab.load(db));path_stats=dict(path_models=models,path_summary=summary)
        return dict(session_id=session,stats_at=time.time(),settled=stats[0],wins=stats[1],fees=stats[2],
            perf_assets=group(by_asset),perf_durations=group(by_duration),pred_n=n,brier=brier,baseline_brier=base,
            calibration=[dict(range=f'{i*20}–{(i+1)*20}%',n=buckets.get(i,(0,None,None))[0],forecast=buckets.get(i,(0,None,None))[1],actual=buckets.get(i,(0,None,None))[2]) for i in range(5)],
            research=research.stats(db,session),research_diagnostics=research.diagnostics(db,session),
            reviews=learning.trade_reviews(db,session),validation=learning.validate(rows),profiles=learning.market_profiles(rows),
            legacy_weights=calibration.weights(learning.unique_forecasts(rows)[:][-5000:]),
            strategy_breakdown=learning.strategy_breakdown(db,session),opportunities=learning.opportunity_review(db,session),usage=learning.usage(db,session),**path_stats)
    finally:db.close()
