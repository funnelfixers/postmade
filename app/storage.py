"""Private S3-compatible media masters and finished exports; never transcode a master."""
import hashlib
import json
import mimetypes
import os
import shutil
import tempfile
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
    with tempfile.TemporaryDirectory(prefix='postmade-master-') as td:
        path = os.path.join(td, os.path.basename(rec['key']))
        client().download_file(BUCKET, rec['key'], path)
        if os.path.getsize(path) != rec['bytes'] or digest(path) != rec['sha256']:
            raise RuntimeError('Downloaded original failed verification')
        yield path, rec['info']


def remove_original(rec):
    if not rec:
        return
    if rec['backend'] == 'bucket':
        client().delete_object(Bucket=BUCKET, Key=rec['key'])
    elif os.path.isfile(rec['path']):
        os.remove(rec['path'])


def output_key(path):
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(config.OUT))
    if rel.startswith('..') or rel == '.':
        raise ValueError('Not a render output')
    return 'renders/' + rel.replace(os.sep, '/')


def archive_output(path):
    """Archive a finished artifact. The small sidecar makes the existing media URL durable."""
    if not enabled() or not os.path.isfile(path):
        return
    rec = put_verified(path, output_key(path))
    marker = path + '.bucket.json'
    with open(marker + '.part', 'w') as f:
        json.dump(rec, f)
    os.replace(marker + '.part', marker)
    os.remove(path)


def output_record(path):
    try:
        key = output_key(path)
        with open(path + '.bucket.json') as f:
            rec = json.load(f)
        return rec if rec['key'] == key else None
    except (OSError, ValueError, KeyError):
        return None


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
