"""Tiny JSON document store on SQLite (one file on the Railway volume)."""
import json, os, sqlite3, threading, time, uuid
from .config import DATA

_lock = threading.RLock()
_db = sqlite3.connect(os.path.join(DATA, 'postmade.db'), check_same_thread=False)
_db.execute('create table if not exists docs (coll text, id text, created real, updated real, data text, primary key (coll, id))')
_db.commit()

def new_id():
    return time.strftime('%y%m%d-%H%M%S-') + uuid.uuid4().hex[:4]

def put(coll, id, data):
    with _lock:
        now = time.time(); data = dict(data); data['id'] = id
        row = _db.execute('select created from docs where coll=? and id=?', (coll, id)).fetchone()
        data.setdefault('created', row[0] if row else now); data['updated'] = now
        _db.execute('insert or replace into docs values (?,?,?,?,?)', (coll, id, data['created'], now, json.dumps(data)))
        _db.commit(); return data

def insert_once(coll, id, data):
    """Atomic unique claim used by the daily scheduler."""
    with _lock:
        now = time.time()
        data = {**data, 'id': id, 'created': now, 'updated': now}
        with _db:
            return _db.execute('insert or ignore into docs values (?,?,?,?,?)',
                               (coll,id,now,now,json.dumps(data))).rowcount == 1

def put_many(entries):
    """Commit a related item and daily reservation in one SQLite transaction."""
    with _lock, _db:
        now = time.time()
        for coll,id,data in entries:
            row = _db.execute('select created from docs where coll=? and id=?',(coll,id)).fetchone()
            data = {**data, 'id':id, 'created':data.get('created',row[0] if row else now), 'updated':now}
            _db.execute('insert or replace into docs values (?,?,?,?,?)',(coll,id,data['created'],now,json.dumps(data)))

def get(coll, id):
    with _lock:
        r = _db.execute('select data from docs where coll=? and id=?', (coll, id)).fetchone()
        return json.loads(r[0]) if r else None

def update(coll, id, **fields):
    with _lock:
        d = get(coll, id) or {}
        d.update(fields); return put(coll, id, d)

def all(coll):
    with _lock:
        return [json.loads(r[0]) for r in _db.execute('select data from docs where coll=? order by created desc', (coll,))]

def delete(coll, id):
    with _lock:
        _db.execute('delete from docs where coll=? and id=?', (coll, id)); _db.commit()

def snapshot():
    """Atomic daily SQLite snapshot on the volume, including WAL, retain seven days."""
    from pathlib import Path
    root = Path(DATA) / 'snapshots'
    root.mkdir(exist_ok=True)
    name = root / time.strftime('%Y-%m-%d.sqlite')
    if name.exists(): return
    temp = name.with_suffix('.partial')
    dest = sqlite3.connect(temp)
    try:
        with _lock: _db.backup(dest)
        if dest.execute('pragma quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('SQLite snapshot check failed')
    finally:
        dest.close()
    temp.replace(name)
    for old in sorted(root.glob('????-??-??.sqlite'))[:-7]:
        old.unlink()

def schedule_snapshots():
    def run():
        while True:
            try: snapshot()
            except Exception:
                import traceback
                traceback.print_exc()
            time.sleep(3600)
    threading.Thread(target=run, daemon=True).start()
