"""Offline maintenance and verified installer backups. Never touch ledger rows."""
import argparse,gzip,hashlib,json,os,shutil,sqlite3,time
from contextlib import closing
from pathlib import Path

def default_path():
    return Path(os.getenv('LOCALAPPDATA',str(Path.home()/'.local/share')))/'PredictionLab'/'journal.sqlite3'

def sizes(path):
    p=Path(path)
    def size(f):return f.stat().st_size if f.exists() else 0
    return {'db':size(p),'sidecars':sum(size(Path(str(p)+x)) for x in ('-wal','-shm')),
            'backups':sum(f.stat().st_size for f in p.parent.glob(p.name+'*.bak')),
            'archives':sum(f.stat().st_size for f in p.parent.glob(p.name+'.telemetry-*.jsonl.gz'))}

def summary(path):
    return ' | '.join(f'{k}: {v/1048576:,.1f} MiB' for k,v in sizes(path).items())

def verified_backup(path,keep=2):
    p=Path(path).resolve()
    dest=p.with_name(p.name+f'.managed-{time.time_ns()}.bak')
    temp=dest.with_suffix('.part')
    try:
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=10)) as src:
            dst=sqlite3.connect(temp)
            try:
                src.backup(dst)
                if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Backup failed integrity check')
            finally:dst.close()
        os.replace(temp,dest)
        # Only rotate backups created by this helper, never legacy/user backups.
        for old in sorted(p.parent.glob(p.name+'.managed-*.bak'),reverse=True)[max(2,keep):]:
            old.unlink()
        return dest
    finally:
        if temp.exists():temp.unlink()

# Only settled market telemetry, never BUY/SELL, settlement, equity, predictions, or ledger.
QUERIES={
    'prediction_history':"event='SAMPLE' AND at<? AND EXISTS (SELECT 1 FROM history_markets h WHERE h.session=prediction_history.session AND h.slug=prediction_history.slug AND h.settled=1)",
    'decision_audit':"kind='DECISION' AND at<? AND EXISTS (SELECT 1 FROM history_markets h WHERE h.session=decision_audit.session AND h.slug=decision_audit.slug AND h.settled=1)",
}
def archive(path,days=7,apply=False):
    if days<1:raise ValueError('Keep at least one day of telemetry')
    p=Path(path).resolve(); cutoff=time.time()-days*86400
    db=sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,timeout=2);db.row_factory=sqlite3.Row
    target=None; temp=None
    try:
        db.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
        counts={table:db.execute(f'SELECT count(*) FROM {table} WHERE {where}',(cutoff,)).fetchone()[0] for table,where in QUERIES.items()}
        if not apply or not sum(counts.values()):return counts,None
        target=p.with_name(p.name+f'.telemetry-{time.time_ns()}.jsonl.gz')
        temp=target.with_suffix('.part')
        digest=hashlib.sha256()
        with gzip.open(temp,'wb',compresslevel=6) as out:
            for table,where in QUERIES.items():
                for row in db.execute(f'SELECT rowid AS archive_rowid,* FROM {table} WHERE {where}',(cutoff,)):
                    line=(json.dumps({'table':table,'row':dict(row)},separators=(',',':'))+'\n').encode()
                    digest.update(line);out.write(line)
        # Read back complete compressed archive before changing SQLite.
        check=hashlib.sha256()
        with gzip.open(temp,'rb') as source:
            for block in iter(lambda:source.read(1048576),b''):check.update(block)
        if digest.digest()!=check.digest():raise RuntimeError('Archive verification failed')
        with open(temp,'rb') as f:os.fsync(f.fileno())
        os.replace(temp,target)
        for table,where in QUERIES.items():
            result=db.execute(f'DELETE FROM {table} WHERE {where}',(cutoff,))
            if result.rowcount!=counts[table]:raise RuntimeError('Archive count changed; transaction cancelled')
        db.commit()
        return counts,target
    finally:
        db.close()
        if temp and temp.exists():temp.unlink()

def compact(path):
    p=Path(path).resolve()
    if shutil.disk_usage(p.parent).free<2*p.stat().st_size:
        raise RuntimeError('Need free disk space of at least twice the current journal size for VACUUM')
    with sqlite3.connect(p.as_uri()+'?mode=rw',uri=True,timeout=2) as db:
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Journal integrity check failed')
        db.execute('VACUUM')
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise RuntimeError('Post-compaction integrity check failed')
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['status','backup','archive','compact'])
    parser.add_argument('--path',type=Path,default=default_path())
    parser.add_argument('--days',type=int,default=7)
    parser.add_argument('--apply',action='store_true',help='Required to remove archived telemetry or compact; close Prediction Lab first')
    a=parser.parse_args(); p=a.path.resolve()
    if a.action=='status':print(summary(p))
    elif a.action=='backup':print('Verified backup:',verified_backup(p))
    elif a.action=='archive':
        if a.apply and input('Close all Prediction Lab windows. Type ARCHIVE to confirm: ')!='ARCHIVE':return
        counts,target=archive(p,a.days,a.apply);print(counts);print('Saved '+str(target) if target else 'No rows removed (preview or no qualifying records)')
    elif a.action=='compact':
        if not a.apply or input('Close Prediction Lab, ensure a verified backup. Type COMPACT to confirm: ')!='COMPACT':return
        compact(p);print(summary(p))
if __name__=='__main__':main()
