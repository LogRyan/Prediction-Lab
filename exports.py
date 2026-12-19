"""Snapshot exports on a worker thread; atomic destination replacement."""
import csv,json,os,sqlite3,tempfile
from pathlib import Path

BASE=('session','slug','asset','minutes','end','at','event')

def flatten(d,prefix=''):
    out={}
    for k,v in d.items():
        key=prefix+k
        if isinstance(v,dict):out.update(flatten(v,key+'_'))
        else:out[key]=json.dumps(v) if isinstance(v,list) else v
    return out

def save(source,destination,kind,session=None):
    source=Path(source).resolve(); destination=Path(destination).resolve()
    protected=[source,Path(str(source)+'-wal'),Path(str(source)+'-shm'),Path(str(source)+'-journal')]
    if destination in protected or any(destination.exists() and p.exists() and os.path.samefile(destination,p) for p in protected):
        raise ValueError('Choose a destination other than the active journal and its sidecars.')
    fd,temporary=tempfile.mkstemp(prefix='.prediction-lab-',suffix='.part',dir=destination.parent)
    os.close(fd)
    try:
        db=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=5)
        try:
            if kind=='backup':
                dst=sqlite3.connect(temporary)
                try:
                    db.backup(dst)
                    if dst.execute('PRAGMA quick_check(1)').fetchone()[0]!='ok':raise ValueError('Backup integrity check failed')
                finally:dst.close()
                message='Complete database backup saved and integrity checked.'
            else:
                with open(temporary,'w',newline='',encoding='utf-8') as f:
                    if kind=='history':
                        db.row_factory=sqlite3.Row; db.execute('BEGIN')
                        query='SELECT * FROM prediction_history WHERE session=? ORDER BY at,rowid'
                        def rows():
                            for row in db.execute(query,(session,)):
                                d=dict(row); payload=json.loads(d.pop('payload'));yield {**d,**flatten(payload,'data_')}
                        fields=set(BASE)
                        for row in rows():fields.update(row)
                        writer=csv.DictWriter(f,fieldnames=list(BASE)+sorted(fields-set(BASE)));writer.writeheader();writer.writerows(rows())
                        message='Prediction history snapshot exported.'
                    else:
                        sql={'trades':'SELECT rowid AS trade_id,*,100.0*pnl/nullif(cost+fee,0) AS roi_pct FROM trades WHERE session=? ORDER BY at DESC',
                             'audit':'SELECT * FROM decision_audit WHERE session=? ORDER BY id'}[kind]
                        cursor=db.execute(sql,(session,)); writer=csv.writer(f);writer.writerow([c[0] for c in cursor.description]);writer.writerows(cursor)
                        message='Complete session trades snapshot exported.' if kind=='trades' else 'Committed audit snapshot exported; pending background records may not be included.'
        finally:db.close()
        os.replace(temporary,destination)
        return message
    finally:
        if os.path.exists(temporary):os.unlink(temporary)
