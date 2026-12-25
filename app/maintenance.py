"""Non-destructive, resumable migration of completed exports and derived cache eviction."""
import os
import re
import shutil
import threading
import time
from pathlib import Path
from . import config, db, storage

MIB = 1024 * 1024
CACHE_BUDGET = int(os.getenv('MEDIA_CACHE_MAX_MB', '768')) * MIB
FREE_TARGET = int(os.getenv('MEDIA_CACHE_FREE_MB', '900')) * MIB
GRACE_SECONDS = 120
BUSY_ITEMS = {'queued', 'working', 'rendering'}
BUSY_CLIPS = {'queued', 'working', 'analysing'}
_state_lock = threading.Lock()
_state = {'state': 'pending', 'migrated_files': 0, 'migrated_bytes': 0,
          'cache_removed_bytes': 0, 'pending_files': 0, 'pending_bytes': 0, 'errors': 0}
_run_lock = threading.Lock()


def state():
    with _state_lock:
        return dict(_state)


def _set(**fields):
    with _state_lock:
        _state.update(fields)


def _increment(**fields):
    with _state_lock:
        for k, v in fields.items():
            _state[k] = _state.get(k, 0) + v


def _managed_folder(root, ident):
    if not ident or os.path.basename(ident) != ident:
        return None
    p = Path(root) / ident
    if p.is_symlink() or not p.is_dir():
        return None
    return p


def export_candidates(item):
    """Only real, completed versions of existing items; never drafts or base/source media."""
    root = _managed_folder(config.OUT, item.get('id'))
    version = int(item.get('version') or 0)
    if not root or version < 1:
        return
    for v in root.iterdir():
        if not re.fullmatch(r'v\d+', v.name) or int(v.name[1:]) > version or v.is_symlink() or not v.is_dir():
            continue
        for parent in (v, v / 'zonder-tekst'):
            if not parent.is_dir() or parent.is_symlink():
                continue
            for file in parent.iterdir():
                name = file.name.lower()
                if file.is_symlink() or not file.is_file() or file.stat().st_size <= 0:
                    continue
                if name.startswith('thumb-') or '.part.' in name or '.tmp.' in name:
                    continue
                if file.suffix.lower() not in ('.mp4', '.zip', '.jpg', '.jpeg', '.png', '.m4a'):
                    continue
                yield file


def _inventory():
    count = size = 0
    for item in db.all('items'):
        try:
            for file in export_candidates(item):
                count += 1
                size += file.stat().st_size
        except (OSError, ValueError):
            continue
    return count, size


def migrate_exports():
    errors = 0
    for item in db.all('items'):
        if item.get('status') in BUSY_ITEMS:
            continue
        for file in list(export_candidates(item)):
            lock = storage.item_lock(item['id'])
            if not lock.acquire(blocking=False):
                break
            try:
                current = db.get('items', item['id'])
                if not current or current.get('status') in BUSY_ITEMS:
                    break
                if not file.is_file():
                    continue
                n = storage.archive_output(str(file))
                if n:
                    _increment(migrated_files=1, migrated_bytes=n)
            except Exception as e:
                errors += 1
                print('Media migration retained local export:', type(e).__name__, flush=True)
            finally:
                lock.release()
    count, size = _inventory()
    _set(pending_files=count, pending_bytes=size)
    return errors


def cache_entries():
    """Only regenerable cache files; no library masters, audio, references or exported posts."""
    for item in db.all('items'):
        folder = _managed_folder(config.OUT, item.get('id'))
        if not folder:
            continue
        for p in folder.iterdir():
            if re.fullmatch(r'(?:base|cut|shot)-[0-9a-f]{12}\.mp4', p.name) and not p.is_symlink() and p.is_file():
                yield p, 'item', item['id']
    for clip in db.all('library'):
        f = clip.get('file')
        if not f or os.path.dirname(os.path.abspath(f)) != os.path.abspath(config.LIB) or not os.path.isfile(f):
            continue
        stem = os.path.splitext(f)[0]
        for suffix in ('.graded.mp4', '.edit.mp4', '.gstrip.jpg', '.strip.jpg'):
            p = Path(stem + suffix)
            if p.is_file() and not p.is_symlink(): yield p, 'clip', clip['id']
    look = Path(config.LIB) / 'look'
    if look.is_dir() and not look.is_symlink():
        for p in look.glob('*.jpg'):
            if p.is_file() and not p.is_symlink() and '.tmp.' not in p.name:
                yield p, 'look', None


def cache_size():
    size = 0
    for p, _, _ in cache_entries():
        try: size += p.stat().st_size
        except OSError: pass
    return size


def cache_has_room():
    """Do not populate every preview on boot or ingest when local disk is tight."""
    return shutil.disk_usage(config.DATA).free > FREE_TARGET and cache_size() < CACHE_BUDGET


def touch(path):
    """Track actual cache access without changing mtime (which invalidates grades)."""
    try:
        st = os.stat(path)
        os.utime(path, ns=(time.time_ns(), st.st_mtime_ns))
    except OSError:
        pass


def prune_cache(grace=GRACE_SECONDS):
    entries = []
    for p, kind, ident in cache_entries():
        try:
            st = p.stat()
            entries.append((max(st.st_atime, st.st_mtime), st.st_size, p, kind, ident))
        except OSError:
            pass
    total = sum(e[1] for e in entries)
    freed = 0
    for used, size, p, kind, ident in sorted(entries):
        if total <= CACHE_BUDGET and shutil.disk_usage(config.DATA).free >= FREE_TARGET:
            break
        if time.time() - used < grace:
            continue
        lock = storage.item_lock(ident) if kind == 'item' else None
        if lock and not lock.acquire(blocking=False):
            continue
        try:
            if kind == 'item':
                doc = db.get('items', ident)
                if not doc or doc.get('status') in BUSY_ITEMS: continue
            else:
                # A rendering or ingesting job may still open a graded proxy.
                if any(x.get('status') in BUSY_ITEMS for x in db.all('items')) or any(x.get('status') in BUSY_CLIPS for x in db.all('library')):
                    continue
            st = p.stat()
            if time.time() - max(st.st_atime, st.st_mtime) < grace: continue
            p.unlink()
            freed += st.st_size
            total -= st.st_size
        except OSError:
            pass
        finally:
            if lock: lock.release()
    _increment(cache_removed_bytes=freed)
    _set(cache_bytes=total)
    return freed


def run_once():
    if not _run_lock.acquire(blocking=False):
        return
    try:
        _set(state='running')
        errors = migrate_exports() if storage.enabled() and storage.ready() else 0
        prune_cache()
        count, size = _inventory()
        done = storage.ready() and count == 0 and errors == 0
        _set(state='ready' if done else 'pending', pending_files=count, pending_bytes=size, errors=errors,
             free_bytes=shutil.disk_usage(config.DATA).free, checked_at=int(time.time()))
        print('Media maintenance:', state(), flush=True)
    except Exception as e:
        _set(state='pending', errors=1)
        print('Media maintenance interrupted:', type(e).__name__, flush=True)
    finally:
        _run_lock.release()


def start():
    def loop():
        # A bucket connection check runs during boot; never migrate if it failed.
        for _ in range(60):
            if not storage.enabled() or storage.ready(): break
            time.sleep(2)
        while True:
            run_once()
            if state()['state'] != 'ready' and storage.enabled() and not storage.ready():
                storage.check_bucket()
            time.sleep(60 if state()['state'] != 'ready' else 300)
    threading.Thread(target=loop, name='media-maintenance', daemon=True).start()
