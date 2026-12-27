"""Private S3-compatible media masters and finished exports; never transcode a master."""
import hashlib
import json
import mimetypes
import os
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from functools import lru_cache

from . import config

BUCKET = os.environ.get('MEDIA_BUCKET', '').strip()


def enabled():
    return bool(BUCKET)


@lru_cache(maxsize=1)
def client():
    import boto3
    from botocore.config import Config
    return boto3.client('s3', endpoint_url=os.environ['MEDIA_ENDPOINT'],
                        region_name=os.environ.get('MEDIA_REGION', 'auto'),
                        aws_access_key_id=os.environ['MEDIA_ACCESS_KEY'],
                        aws_secret_access_key=os.environ['MEDIA_SECRET_KEY'],
                        config=Config(signature_version='s3v4', s3={'addressing_style': os.environ.get('MEDIA_URL_STYLE', 'path')},
                                      request_checksum_calculation='when_required', response_checksum_validation='when_required',
                                      connect_timeout=5, read_timeout=30, retries={'max_attempts': 2}))


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def put_verified(path, key):
    size, sha = os.path.getsize(path), digest(path)
    client().upload_file(path, BUCKET, key, ExtraArgs={'Metadata': {'sha256': sha},
                        'ContentType': mimetypes.guess_type(path)[0] or 'application/octet-stream'})
    head = client().head_object(Bucket=BUCKET, Key=key)
    if head['ContentLength'] != size or head.get('Metadata', {}).get('sha256') != sha:
        raise RuntimeError('Media storage verification failed; local file retained')
    return {'key': key, 'bytes': size, 'sha256': sha}


def archive_original(lid, path, info):
    ext = os.path.splitext(path)[1].lower()
    if enabled():
        rec = put_verified(path, 'originals/' + lid + ext)
        return {**rec, 'backend': 'bucket', 'info': info}
    folder = os.path.join(config.DATA, 'originals')
    os.makedirs(folder, exist_ok=True)
    dst = os.path.join(folder, lid + ext)
    shutil.copyfile(path, dst + '.part')
    sha = digest(path)
    if digest(dst + '.part') != sha:
        raise RuntimeError('Original copy verification failed')
    os.replace(dst + '.part', dst)
    return {'backend': 'local', 'path': dst, 'bytes': os.path.getsize(dst), 'sha256': sha, 'info': info}


def original_record(clip):
    # Only managed library clips, not arbitrary paths or reference videos.
    if os.path.dirname(os.path.abspath(clip)) != os.path.abspath(config.LIB):
        return None
    from . import db
    row = db.get('library', os.path.splitext(os.path.basename(clip))[0])
    return (row or {}).get('original') if (row or {}).get('kind') == 'video' else None


MASTERS = os.path.join(tempfile.gettempdir(), 'postmade-masters')   # the container's own disk, not the volume
MASTERS_MAX = int(os.getenv('MASTER_CACHE_MAX_MB', '2048')) * 1024 * 1024
_masters_guard = threading.Lock()
_master_locks, _masters_used = {}, {}


def _master_path(rec):
    return os.path.join(MASTERS, rec['sha256'] + os.path.splitext(rec['key'])[1])


def _master_room(need=0):
    """Drop the originals used longest ago, never one a render is reading. Call with _masters_guard held."""
    files = []
    for name in os.listdir(MASTERS):
        path = os.path.join(MASTERS, name)
        if _masters_used.get(path) or name.endswith('.part'): continue
        st = os.stat(path); files.append((st.st_mtime, st.st_size, path))
    total = need + sum(f[1] for f in files)
    for _, size, path in sorted(files):
        if total <= MASTERS_MAX: break
        os.remove(path); total -= size


@contextmanager
def _bucket_master(rec):
    """The original from the bucket, kept for the next render: every edit and every repair of a reel downloaded its 4K videos again."""
    path = _master_path(rec)
    os.makedirs(MASTERS, exist_ok=True)
    with _masters_guard:
        _masters_used[path] = _masters_used.get(path, 0) + 1
        lock = _master_locks.setdefault(path, threading.Lock())
    try:
        with lock:
            if not os.path.isfile(path) or os.path.getsize(path) != rec['bytes']:
                with _masters_guard: _master_room(rec['bytes'])
                part = path + '.part'
                try:
                    client().download_file(BUCKET, rec['key'], part)
                    if os.path.getsize(part) != rec['bytes'] or digest(part) != rec['sha256']:
                        raise RuntimeError('Downloaded original failed verification')
                    os.replace(part, path)
                finally:
                    if os.path.exists(part): os.remove(part)
            os.utime(path)
        yield path
    finally:
        with _masters_guard:
            _masters_used[path] -= 1
            if not _masters_used[path]: _masters_used.pop(path)
            _master_room()


@contextmanager
def original(clip):
    rec = original_record(clip)
    if not rec:
        yield None
        return
    if rec['backend'] == 'local':
        path = rec['path']
        if not os.path.isfile(path) or os.path.getsize(path) != rec['bytes']:
            raise RuntimeError('Original video is missing; re-upload it to render at full quality')
        yield path, rec['info']
        return
    if not enabled():
        raise RuntimeError('Original video is in the media bucket, but that storage is not configured')
    with _bucket_master(rec) as path:
        yield path, rec['info']


def remove_original(rec):
    if not rec:
        return
    if rec['backend'] == 'bucket':
        client().delete_object(Bucket=BUCKET, Key=rec['key'])
        try: os.remove(_master_path(rec))
        except OSError: pass
    elif os.path.isfile(rec['path']):
        os.remove(rec['path'])


def output_key(path):
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(config.OUT))
    if rel.startswith('..') or rel == '.':
        raise ValueError('Not a render output')
    return 'renders/' + rel.replace(os.sep, '/')


_item_locks = {}
_locks_guard = threading.Lock()


def item_lock(item_id):
    with _locks_guard:
        return _item_locks.setdefault(item_id, threading.RLock())


def _identity(path):
    st = os.stat(path, follow_symlinks=False)
    return st.st_ino, st.st_size, st.st_mtime_ns


def verify_remote(rec):
    """Read the whole object back, without using additional local disk."""
    obj = client().get_object(Bucket=BUCKET, Key=rec['key'])
    body = obj['Body']
    sha = hashlib.sha256()
    size = 0
    try:
        for chunk in body.iter_chunks(chunk_size=1024 * 1024):
            sha.update(chunk)
            size += len(chunk)
    finally:
        body.close()
    if size != rec['bytes'] or sha.hexdigest() != rec['sha256']:
        raise RuntimeError('Archived media read-back failed; local file retained')


def archive_output(path):
    """Move a finished artifact only after full byte-for-byte read-back.
    The atomically written marker keeps every existing download URL working."""
    if not enabled() or not os.path.isfile(path) or os.path.islink(path):
        return 0
    original = _identity(path)
    rec = output_record(path)
    # A previous run might have crashed after writing the marker; reconcile rather
    # than uploading a duplicate. Missing or corrupt object is re-uploaded.
    if rec and rec.get('bytes') == original[1] and rec.get('sha256') == digest(path):
        try: verify_remote(rec)
        except Exception: rec = None
    else:
        rec = None
    if not rec:
        rec = put_verified(path, output_key(path))
        verify_remote(rec)
    if _identity(path) != original:
        raise RuntimeError('Export changed during migration; local file retained')
    marker = path + '.bucket.json'
    with open(marker + '.part', 'w') as f:
        json.dump(rec, f); f.flush(); os.fsync(f.fileno())
    os.replace(marker + '.part', marker)
    # Persist the marker before unlinking the original across a service restart.
    fd = os.open(os.path.dirname(path), os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)
    os.remove(path)
    return original[1]



def output_record(path):
    try:
        key = output_key(path)
        with open(path + '.bucket.json') as f:
            rec = json.load(f)
        return rec if rec['key'] == key else None
    except (OSError, ValueError, KeyError):
        return None


def pinned_file(path, **kw):
    """Serve the opened inode even if migration/eviction unlinks its name.
    Railway runs Linux; /proc/self/fd is private to the serving process."""
    from starlette.responses import FileResponse
    class PinnedFileResponse(FileResponse):
        async def __call__(self, scope, receive, send):
            try: await super().__call__(scope, receive, send)
            finally: os.close(fd)
    fd = os.open(path, os.O_RDONLY)
    try:
        # Keep mtime stable because the render cache uses it for invalidation.
        st = os.fstat(fd)
        try: os.utime(fd, ns=(time.time_ns(), st.st_mtime_ns))
        except OSError: pass
        kw.setdefault('media_type', mimetypes.guess_type(path)[0] or 'application/octet-stream')
        return PinnedFileResponse(f'/proc/self/fd/{fd}', stat_result=st, **kw)
    except Exception:
        os.close(fd)
        raise


@contextmanager
def output_local(path):
    if os.path.isfile(path):
        yield path
        return
    rec = output_record(path)
    if not rec:
        raise FileNotFoundError(path)
    with tempfile.TemporaryDirectory(prefix='postmade-output-') as td:
        p = os.path.join(td, os.path.basename(path))
        client().download_file(BUCKET, rec['key'], p)
        if digest(p) != rec['sha256']:
            raise RuntimeError('Archived output failed verification')
        yield p


def remove_outputs(folder):
    for root, _, files in os.walk(folder):
        for f in files:
            if f.endswith('.bucket.json'):
                rec = output_record(os.path.join(root, f[:-len('.bucket.json')]))
                if rec:
                    client().delete_object(Bucket=BUCKET, Key=rec['key'])

# One private round-trip on boot: ensures the deployment can really write and read.
_ready = False


def check_bucket():
    global _ready
    if not enabled():
        return
    key = 'health/' + uuid.uuid4().hex
    try:
        with tempfile.TemporaryDirectory() as td:
            a = os.path.join(td, 'probe')
            b = os.path.join(td, 'download')
            with open(a, 'wb') as f:
                f.write(os.urandom(64))
            rec = put_verified(a, key)
            client().download_file(BUCKET, key, b)
            if digest(b) != rec['sha256']:
                raise RuntimeError('Media bucket integrity check failed')
            client().delete_object(Bucket=BUCKET, Key=key)
            _ready = True
            print('Media bucket round-trip verified', flush=True)
    except Exception as e:
        print('Media bucket connectivity check failed:', type(e).__name__, flush=True)
        try: client().delete_object(Bucket=BUCKET, Key=key)
        except Exception: pass


def ready():
    return _ready
