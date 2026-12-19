"""5.1 regression: official metadata provenance, display-only quotes and isolated learning."""
import json, tempfile, time, unittest
from pathlib import Path
from engine import Engine, Journal, DEFAULT, fixed_config, paper_allocation, simulate_fill, simulate_sale, fee_per_share
from test_501 import fixture,make_book
import continuity, decision, learning, research, shadow, audit

class AdaptiveExecution(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'journal.sqlite3'
        self.e=Engine(self.path); self.e.j=Journal(self.path); self.e.s=self.e.j.session()['id']; self.e.cfg=DEFAULT.copy()
        self.now=time.time(); self.m=fixture(self.now); self.m['condition']='condition'
    def tearDown(self):
        self.e.j.db.close(); self.temp.cleanup()
    def test_official_target_persists_restart_and_never_crosses_identity(self):
        db=self.e.j.db; now=self.now
        continuity.retain_target(db,self.m.copy(),now)
        self.e.j.db.close(); self.e.j=Journal(self.path); db=self.e.j.db
        missing=dict(self.m,target=None)
        found=continuity.retain_target(db,missing,now+2)
        self.assertEqual(found['target'],100)
        self.assertEqual(found['target_source'],'Cached official metadata')
        self.assertEqual(found['target_observed'],now)
        for other in (dict(self.m,slug='other',target=None),dict(self.m,condition='different',target=None),dict(self.m,tokens={'UP':'x','DOWN':'y'},target=None),dict(self.m,end=now+999,target=None)):
            self.assertIsNone(continuity.retain_target(db,other,now)['target'])
        updated=continuity.retain_target(db,dict(self.m,target=101),now+3)
        self.assertEqual(updated['target'],101)
        self.assertEqual(continuity.retain_target(db,dict(self.m,target=float('nan')),now+4)['target'],101)
    def test_complementary_quotes_display_only(self):
        e=self.e; now=self.now; e.markets[('BTC',5)]=self.m
        e.books={'u':make_book(now,.45,None),'d':make_book(now,.52,None)}
        e.running=True
        e.evaluate(); v=e.views[0]
        self.assertEqual(v['forecast_status'],'partial'); self.assertEqual(v['forecast_source'],'Complementary quote interval')
        self.assertAlmostEqual(v['display_prob'],.465); self.assertIsNone(v['prob']);self.assertIsNone(v['edge'])
        self.assertEqual(e.j.rows('SELECT * FROM trades'),[])
        e.books['d'].ts=now-10
        e.evaluate(); self.assertEqual(e.views[0]['forecast_status'],'last_known')
    def test_no_forecast_from_crossed_or_one_bound(self):
        now=self.now
        for u,d in ((make_book(now,.7,None),make_book(now,.5,None)),(make_book(now,.4,None),None)):
            result=decision.display_prediction(u,d,[],self.m,now)
            self.assertEqual(result['forecast_status'],'unavailable')
    def test_controls_and_asset_headroom(self):
        cfg=fixed_config({'paper_scale_in':True,'paper_reentry_ms':3500})
        self.assertTrue(cfg['paper_scale_in']); self.assertEqual(cfg['paper_reentry_ms'],3500)
        cfg=fixed_config({'paper_scale_in':'yes','paper_reentry_ms':-1})
        self.assertFalse(cfg['paper_scale_in']);self.assertEqual(cfg['paper_reentry_ms'],2000)
        result=paper_allocation(9000,10000,790,.7,.5,.01,120,5,False,DEFAULT,asset_exposure=790)
        self.assertAlmostEqual(result['budget'],10);self.assertAlmostEqual(result['asset_remaining'],10)
    def test_new_shadow_wallets_isolated_and_thresholds(self):
        e=self.e; now=self.now; e.running=True
        u=make_book(now,.49,.50); d=make_book(now,.49,.51)
        p=.535; sides=[(p-.5-fee_per_share(.5,.05),'UP',p,u),(1-p-.51-fee_per_share(.51,.05),'DOWN',1-p,d)]
        for name in shadow.POLICIES:shadow.enter(e,self.m,sides,now,fee_per_share,[(now,100)],name)
        rows=e.j.rows('SELECT * FROM research_trades')
        self.assertEqual({r['strategy'] for r in rows},{'Edge 1pp / hold','Edge 1pp / managed','Edge 1pp / value','Edge 1pp / adaptive value'})
        self.assertAlmostEqual(rows[0]['cost'],rows[1]['cost'])
        for name in shadow.POLICIES:shadow.enter(e,self.m,sides,now,fee_per_share,[(now,100)],name)
        self.assertEqual(len(e.j.rows('SELECT * FROM research_trades')),4)
        self.assertEqual(e.j.session()['cash'],1000);self.assertEqual(e.j.rows('SELECT * FROM trades'),[])
        e.j.settle(self.m['slug'],'UP')
        self.assertTrue(all(r['pnl']>0 for r in e.j.rows('SELECT * FROM research_trades')))
        self.assertEqual(e.j.session()['cash'],1000)
    def test_opportunity_dedup_and_partial_cost(self):
        e=self.e; m=self.m; now=self.now
        payload={'running':True,'action':'SKIP','reason':'Waiting for target price','side':'UP','edge_per_share':.03}
        with e.j.db:
            for at in (now-1,now):
                e.j.db.execute('INSERT INTO decision_audit(session,kind,slug,at,payload) VALUES(?,?,?,?,?)',(e.s,'DECISION',m['slug'],at,json.dumps(payload)))
            e.j.history(e.s,m,now,'SETTLED',{'outcome':'UP'})
        r=learning.opportunity_review(e.j.db,e.s)[0]
        self.assertEqual((r['markets'],r['positive_edge'],r['resolved'],r['correct']),(1,1,1,1))
        fill=simulate_fill({.5:100},10,.05)
        self.assertTrue(e.j.enter(e.s,m,'UP',.6,.5,fill,now,{'entry_type':'directional','expected_edge':.04}))
        lot=e.j.rows('SELECT rowid AS trade_id,* FROM trades')[0]
        self.assertTrue(e.j.sell(e.s,m['slug'],simulate_sale({.6:100},fill['qty']/2,.05),now+1,'Manual user override',trade_id=lot['trade_id']))
        u=learning.usage(e.j.db,e.s)
        self.assertEqual(u['buys'],1); self.assertAlmostEqual(u['turnover'],fill['total'])
        entry=next(r for r in learning.strategy_breakdown(e.j.db,e.s) if r['group']=='Entry')
        self.assertAlmostEqual(entry['cost'],fill['total']/2)
    def test_export_atomic_and_backward_compatible(self):
        import exports,csv,sqlite3
        e=self.e; fill=simulate_fill({.5:100},5,.05)
        e.j.enter(e.s,self.m,'UP',.6,.5,fill,self.now,{'entry_type':'directional'})
        for kind in ('trades','history','audit','backup'):
            dest=Path(self.temp.name)/(kind+('.sqlite3' if kind=='backup' else '.csv'))
            exports.save(self.path,dest,kind,e.s)
            self.assertTrue(dest.exists())
            if kind=='backup':
                with sqlite3.connect(dest) as db:self.assertEqual(db.execute('SELECT count(*) FROM trades').fetchone()[0],1)
            elif kind=='history':
                with dest.open() as f:self.assertEqual(next(csv.DictReader(f))['event'],'BUY')
        with self.assertRaises(ValueError):exports.save(self.path,self.path,'trades',e.s)
        self.assertEqual(e.j.rows('SELECT count(*) n FROM trades')[0]['n'],1)
    def test_audit_nonfinite_feature_does_not_lose_record(self):
        writer=audit.AuditWriter(self.path);writer.start()
        self.assertTrue(writer.submit(self.e.s,'DECISION','x',self.now,{'features':{'sigma':float('nan')}}))
        self.assertTrue(writer.close())
        item=self.e.j.rows('SELECT payload FROM decision_audit')[0]
        self.assertIsNone(json.loads(item['payload'])['features']['sigma'])
    def test_invalid_out_of_order_delta_invalidates_book(self):
        b=make_book(self.now)
        self.assertFalse(b.update({'side':'BUY','price':'.45','size':'5'},self.now-1))
        self.assertFalse(b.valid)

if __name__=='__main__':unittest.main()
