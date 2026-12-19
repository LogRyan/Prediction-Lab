"""5.2 paper policy and non-destructive storage regressions."""
import tempfile,time,unittest,json,gzip,sqlite3
from pathlib import Path
from unittest.mock import patch
import engine,policy,storage,telemetry,audit

class PolicyTests(unittest.TestCase):
    def test_value_exit_keeps_baseline_and_other_exits(self):
        pos={'qty':100,'at':0,'end':300,'minutes':5,'detail':'{}'}
        sale={'net':80,'complete':True}
        self.assertEqual(engine.managed_exit(pos,sale,75,.95,0,5,0,0,30),'91% probability profit exit')
        self.assertIsNone(engine.managed_exit(pos,sale,75,.95,0,5,0,0,30,value_aware=True))
        self.assertEqual(engine.managed_exit(pos,{'net':95,'complete':True},75,.95,0,5,0,0,30,value_aware=True),'91% probability profit exit')
        self.assertEqual(engine.managed_exit(pos,{'net':95,'complete':True},50,.95,0,5,0,0,30,value_aware=True),'Instant 60% net ROI exit')
    def test_reentry_requires_change_and_excludes_partial_count(self):
        t={'qty':10,'cost':5,'fee':.1,'side':'UP','prob':.65,'pnl':-1}
        closed=[(t,{'exit':{'at':100}}),(t,{'partial':True,'exit':{'at':90}})]
        self.assertIn('cooldown',policy.reentry_gate(closed,'UP',.70,.5,.05,110,5)[0])
        self.assertIn('stronger',policy.reentry_gate(closed,'UP',.70,.5,.02,140,5)[0])
        self.assertIn('changed',policy.reentry_gate(closed,'UP',.65,.5,.05,140,5)[0])
        self.assertEqual(policy.reentry_gate(closed,'UP',.70,.5,.05,140,5),(None,.04))
        self.assertIn('limit',policy.reentry_gate(closed+[(t,{'exit':{'at':110}})],'UP',.8,.4,.1,150,5)[0])
    def test_settings_migration_and_compact(self):
        cfg=engine.fixed_config({'paper_policy':'invalid','logging_profile':'invalid'})
        self.assertEqual(cfg['paper_policy'],policy.BASELINE);self.assertEqual(cfg['logging_profile'],'Balanced')
        self.assertEqual(engine.fixed_config({'paper_policy':policy.VALUE})['paper_policy'],policy.VALUE)
        d={'reason':'Waiting for target price','features':{'x':3},'edge_per_share':.04}
        self.assertEqual(telemetry.compact_decision(d),{'reason':d['reason'],'edge_per_share':.04})
        self.assertEqual(telemetry.profile({'logging_profile':'Research'})[0],5)
    def test_audit_heartbeat_and_actual_trade_action(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'j.db';e=engine.Engine(path);e.j=engine.Journal(path);e.s=e.j.session()['id'];e.cfg=engine.DEFAULT.copy()
            e.audit=audit.AuditWriter(path);e.audit.start()
            e.views=[{'slug':'x','reason':'Waiting for target price'}]
            with patch('engine.time.time',return_value=1000):e.record_decisions()
            with patch('engine.time.time',return_value=1005):e.record_decisions()
            e.views[0]['action']='BUY'
            with patch('engine.time.time',return_value=1006):e.record_decisions()
            self.assertTrue(e.audit.close());self.assertEqual(len(e.j.rows('SELECT * FROM decision_audit')),2);e.j.db.close()

class StorageTests(unittest.TestCase):
    def test_verified_backup_rotation_and_legacy_preservation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'journal.sqlite3'; j=engine.Journal(p);j.session();j.db.close()
            old=Path(str(p)+'.pre-5.1-123.bak');old.write_text('legacy')
            for _ in range(3):storage.verified_backup(p)
            self.assertEqual(len(list(p.parent.glob('*.managed-*.bak'))),2);self.assertTrue(old.exists())
            self.assertEqual(storage.sizes(p)['db'],p.stat().st_size)
    def test_archive_preview_apply_protects_financial_and_unresolved_history(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'journal.sqlite3';j=engine.Journal(p);sid=j.session()['id'];now=time.time()-10*86400
            m={'slug':'closed','asset':'BTC','minutes':5,'end':now+300}
            with j.db:
                j.history(sid,m,now,'SAMPLE',{'prob':.6})
                j.history(sid,m,now,'SETTLED',{'outcome':'UP'})
                j.history(sid,dict(m,slug='unresolved'),now,'SAMPLE',{})
                j.history(sid,m,now,'BUY',{'total':5.})
                j.db.execute("INSERT INTO decision_audit(session,kind,slug,at,payload) VALUES(?,?,?,?,?)",(sid,'DECISION','closed',now,'{}'))
                j.db.execute("INSERT INTO decision_audit(session,kind,slug,at,payload) VALUES(?,?,?,?,?)",(sid,'SYSTEM','closed',now,'{}'))
            j.db.close()
            counts,target=storage.archive(p,7);self.assertEqual(counts,{'prediction_history':1,'decision_audit':1});self.assertIsNone(target)
            counts,target=storage.archive(p,7,True)
            with gzip.open(target,'rt') as f:rows=[json.loads(s) for s in f]
            self.assertEqual(len(rows),2);self.assertEqual(rows[0]['row']['payload'],'{"prob":0.6}')
            with sqlite3.connect(p) as db:
                self.assertEqual(db.execute('SELECT event FROM prediction_history ORDER BY rowid').fetchall(),[('SETTLED',),('SAMPLE',),('BUY',)])
                self.assertEqual(db.execute('SELECT kind FROM decision_audit').fetchall(),[('SYSTEM',)])
                self.assertEqual(db.execute('SELECT cash FROM sessions').fetchone()[0],1000)
            storage.compact(p)
    def test_archive_failure_leaves_history(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'journal.sqlite3';j=engine.Journal(p);sid=j.session()['id'];now=time.time()-10*86400
            m={'slug':'closed','asset':'BTC','minutes':5,'end':now+300}
            with j.db:j.history(sid,m,now,'SAMPLE',{});j.history(sid,m,now,'SETTLED',{})
            j.db.close()
            with patch('storage.os.replace',side_effect=OSError('disk full')):
                with self.assertRaises(OSError):storage.archive(p,7,True)
            with sqlite3.connect(p) as db:self.assertEqual(db.execute('SELECT count(*) FROM prediction_history').fetchone()[0],2)

if __name__=='__main__':unittest.main()
