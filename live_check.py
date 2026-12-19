import tempfile,time,json
from pathlib import Path
from engine import Engine,DEFAULT
with tempfile.TemporaryDirectory() as folder:
    engine=Engine(Path(folder)/'live.sqlite3'); engine.start(); started=time.time(); ready=False
    while time.time()-started<32:
        s=engine.state
        if s.get('fatal'): raise RuntimeError(s['fatal'])
        if s.get('markets') and not ready:engine.commands.put(('start',dict(DEFAULT)));ready=True
        if int(time.time()-started)%5==0 and s:
            print(json.dumps({'markets':len(s.get('markets',[])),'fresh':sum(m['prob'] is not None for m in s.get('markets',[])),'spot':sum(m['spot'] is not None for m in s.get('markets',[])),'leaders':len(s.get('leaders',[])),'trades':len(s.get('trades',[])),'status':s.get('status')},default=str),flush=True);time.sleep(1)
        if s.get('markets') and sum(m['prob'] is not None for m in s['markets'])>=8 and len(s.get('leaders',[])) and sum(m['spot'] is not None for m in s['markets'])>=8: break
        time.sleep(.35)
    s=engine.state; print('FINAL:',json.dumps({'markets':len(s.get('markets',[])),'fresh':sum(m['prob'] is not None for m in s.get('markets',[])),'spot':sum(m['spot'] is not None for m in s.get('markets',[])),'leaders':len(s.get('leaders',[])),'trades':len(s.get('trades',[])),'status':s.get('status')},default=str),flush=True); engine.commands.put(('quit',None)); time.sleep(1)
    assert s.get('markets') and any(m['prob'] is not None for m in s['markets']), 'No live book prediction'
