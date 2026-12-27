import os

DATA = os.environ.get('DATA_DIR', '/data')
LIB = os.path.join(DATA, 'library')
REF = os.path.join(DATA, 'refs')
OUT = os.path.join(DATA, 'renders')
UP = os.path.join(DATA, 'uploads')
for d in (DATA, LIB, REF, OUT, UP):
    os.makedirs(d, exist_ok=True)

APP_PASSWORD = os.environ.get('APP_PASSWORD', '')
SECRET = os.environ.get('APP_SECRET') or (APP_PASSWORD + '-postmade-secret')
PUBLIC_URL = os.environ.get('PUBLIC_URL', '').rstrip('/') or (
    'https://' + os.environ['RAILWAY_PUBLIC_DOMAIN'] if os.environ.get('RAILWAY_PUBLIC_DOMAIN') else '')

ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY', '')
CLAUDE_MODEL = os.environ.get('CLAUDE_MODEL', 'claude-sonnet-5-5')
WRITER_MODEL = os.environ.get('WRITER_MODEL', 'claude-opus-5-5')   # the voice pass: only the words, so the strongest writer is worth it
SEARCH_MODEL = os.environ.get('SEARCH_MODEL', 'claude-haiku-5-5')   # clip search: a few words in and out, he waits for it while typing
WRITER_SPEED = os.environ.get('WRITER_SPEED', '').strip().lower()   # 'fast': see ai._send
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')
ELEVENLABS_API_KEY = os.environ.get('ELEVENLABS_API_KEY', '').strip()
ELEVENLABS_VOICE_ID = os.environ.get('ELEVENLABS_VOICE_ID', '').strip()
ELEVENLABS_MODEL = os.environ.get('ELEVENLABS_MODEL', '').strip() or 'eleven_v4'
TRANSCRIBE_MODEL = os.environ.get('TRANSCRIBE_MODEL', 'whisper-1')
# Spoken language for voice input. Whisper's auto-detect hears short Dutch clips as German, so pin it.
TRANSCRIBE_LANGUAGE = os.environ.get('TRANSCRIBE_LANGUAGE', 'nl')
APIFY_TOKEN = os.environ.get('APIFY_TOKEN', '')

TZ = os.environ.get('TZ_NAME', 'Europe/Amsterdam')
POSH = os.environ.get('POSH', '').strip().lower() in ('1', 'true', 'on', 'yes')   # Ask Posh chat as Home (off until tested on staging)
