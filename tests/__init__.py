"""All tests share one temporary data dir: app.config reads DATA_DIR once, at first import."""
import os, tempfile
os.environ['DATA_DIR'] = tempfile.mkdtemp(prefix='postmade-test-')
