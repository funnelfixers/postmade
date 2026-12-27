"""The audio of a finished reel: the music under it, or the voice in it, as a file of its own."""
import asyncio, json, os, shutil, subprocess, tempfile, unittest

from fastapi import HTTPException
from app import config, db, main


def _reel(path):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=30:d=1', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
                    '-c:v', 'libx264', '-c:a', 'aac', path], check=True)


async def _body(resp):
    parts = []
    async def send(m):
        if m['type'] == 'http.response.body': parts.append(m.get('body', b''))
    async def receive(): return {'type': 'http.disconnect'}
    await resp({'type': 'http', 'method': 'GET', 'headers': []}, receive, send)
    return b''.join(parts)


class AudioExport(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(dir=config.OUT); self.v = os.path.join(self.d, 'reel.mp4'); _reel(self.v)

    def tearDown(self):
        db.delete('items', 'audio-test'); shutil.rmtree(self.d)

    def item(self, **outputs):
        return db.put('items', 'audio-test', {'id': 'audio-test', 'kind': 'reel', 'status': 'ready', 'version': 3, 'outputs': {'video': self.v, **outputs}})

    def test_voice_reel_gives_only_the_voice(self):
        it = self.item(voice=True, preview=self.v)
        self.assertEqual(main._item_view(it)['media']['voice_file'], '/api/items/audio-test/voice.m4a?version=3')
        out = os.path.join(self.d, 'got.m4a')
        with open(out, 'wb') as f: f.write(asyncio.run(_body(main.voice_export('audio-test', 3))))
        streams = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', out]))['streams']
        self.assertEqual([s['codec_type'] for s in streams], ['audio'])
        self.assertAlmostEqual(float(streams[0]['duration']), 1, delta=.05)

    def test_no_voice_or_an_older_version_gives_nothing(self):
        it = self.item()
        self.assertIsNone(main._item_view(it)['media']['voice_file'])
        with self.assertRaises(HTTPException): main.voice_export('audio-test', 3)
        self.item(voice=True)
        with self.assertRaises(HTTPException): main.voice_export('audio-test', 2)


if __name__ == '__main__': unittest.main()
