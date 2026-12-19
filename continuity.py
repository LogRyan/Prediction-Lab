"""Official target provenance and display-only recovery; never guesses a target."""
import json, math
SCHEMA="""CREATE TABLE IF NOT EXISTS official_targets(
 slug TEXT PRIMARY KEY, identity TEXT NOT NULL, target REAL NOT NULL, observed REAL NOT NULL);
CREATE INDEX IF NOT EXISTS official_targets_observed ON official_targets(observed);"""

def valid_target(value):
    try:
        p=float(value)
        return p if math.isfinite(p) and p>0 else None
    except (ValueError,TypeError): return None

def identity(m):
    return json.dumps([m['condition'],m['start'],m['end'],m['tokens']],sort_keys=True,separators=(',',':'))

def retain_target(db,m,now):
    """Only reuse a value for the identical official event and token pair."""
    key=identity(m); target=valid_target(m.get('target'))
    old=db.execute('SELECT identity,target,observed FROM official_targets WHERE slug=?',(m['slug'],)).fetchone()
    if target is not None:
        if not old or old[0]!=key or old[1]!=target:
            with db: db.execute('INSERT OR REPLACE INTO official_targets VALUES(?,?,?,?)',(m['slug'],key,target,now))
        m.update(target=target,target_source='Official metadata',target_observed=now)
    elif old and old[0]==key and valid_target(old[1]) is not None:
        m.update(target=old[1],target_source='Cached official metadata',target_observed=old[2])
    else:
        m.update(target=None,target_source='Waiting for official metadata',target_observed=None)
    return m
