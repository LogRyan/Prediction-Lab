"""Bounded background telemetry; financial ledger writes stay synchronous and atomic."""
import json, math, queue, sqlite3, threading, time

SCHEMA = '''
CREATE TABLE IF NOT EXISTS decision_audit(
 id INTEGER PRIMARY KEY, session INTEGER, kind TEXT NOT NULL,
 slug TEXT, at REAL NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS decision_audit_session ON decision_audit(session,at);
'''
def finite_json(value):
    """Keep an otherwise usable decision if an optional feature is NaN/Inf."""
    if isinstance(value,float) and not math.isfinite(value):return None
    if isinstance(value,dict):return {k:finite_json(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [finite_json(v) for v in value]
    return value

class AuditWriter:
    def __init__(self,path,capacity=4096):
        self.path=path
        self.queue=queue.Queue(maxsize=capacity)
        self.stopping=threading.Event()
        self.thread=threading.Thread(target=self._run,name='decision-audit',daemon=True)
        self.written=0; self.dropped=0; self.error=None
    def start(self):
        self.thread.start()
    def submit(self,session,kind,slug,at,payload):
        if self.stopping.is_set() or self.error:
            self.dropped+=1; return False
        try:
            self.queue.put_nowait((session,kind,slug,at,json.dumps(finite_json(payload),allow_nan=False,separators=(',',':'))))
            return True
        except (queue.Full,ValueError,TypeError):
            self.dropped+=1; return False
    def _run(self):
        db=None
        try:
            db=sqlite3.connect(self.path,timeout=5)
            db.executescript(SCHEMA)
            while not self.stopping.is_set() or not self.queue.empty():
                try: first=self.queue.get(timeout=.2)
                except queue.Empty: continue
                batch=[first]
                while len(batch)<128:
                    try: batch.append(self.queue.get_nowait())
                    except queue.Empty: break
                try:
                    with db:
                        db.executemany('INSERT INTO decision_audit(session,kind,slug,at,payload) VALUES(?,?,?,?,?)',batch)
                    self.written+=len(batch)
                except sqlite3.Error as exc:
                    self.dropped+=len(batch)
                    self.error=str(exc)
                    break
        except Exception as exc:
            self.error=str(exc)
        finally:
            if self.error:
                while True:
                    try:self.queue.get_nowait();self.dropped+=1
                    except queue.Empty:break
            if db: db.close()
    def status(self):
        return f'{self.written} saved | {self.queue.qsize()} queued | {self.dropped} dropped'+(f' | ERROR: {self.error}' if self.error else '')
    def close(self,timeout=8):
        self.stopping.set(); self.thread.join(timeout)
        return not self.thread.is_alive() and self.error is None and self.queue.empty()
