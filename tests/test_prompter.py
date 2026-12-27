"""Teleprompter: the script Cue writes, and a browser recording made into a normal video."""
import os, subprocess, tempfile, unittest
from unittest import mock

os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
import numpy as np
from app import ai, db, jobs, media, prompter, talkinghead


class Script(unittest.TestCase):
    def ask(self, answer, *a):
        with mock.patch.object(ai, 'claude_json', return_value=answer) as m: return prompter.script({}, *a), m.call_args[0][1]

    def test_words_only(self):
        r, _ = self.ask({'hooks': ['I *quit*.', 'I quit.', 'Nobody saw me leave.'], 'rest': ' Then I *started* again. ', 'question': None}, 'quitting')
        self.assertEqual(r, {'script': 'I quit.\n\nThen I started again.', 'hooks': ['I quit.', 'Nobody saw me leave.'], 'question': ''})
        with self.assertRaises(ai.AIError): self.ask({'hooks': ['I quit.'], 'rest': ''}, 'quitting')

    def test_too_long_ends_on_a_sentence(self):
        r, _ = self.ask({'hooks': ['Short one.', 'A much longer first sentence that he could pick instead.'], 'rest': 'This is one sentence. ' * 100}, 'x')
        self.assertLessEqual(len(r['script']), prompter.MAX); self.assertTrue(r['script'].endswith('sentence.'))
        self.assertLessEqual(len(r['script']) - len(r['hooks'][0]) + len(r['hooks'][1]), prompter.MAX)   # also after picking the longest one

    def test_change_sends_the_current_script(self):
        _, parts = self.ask({'rest': 'New.'}, 'idea', 'Old script.', 'shorter')
        sent = '\n'.join(p for p in parts if p); self.assertIn('Old script.', sent); self.assertIn('CHANGE: shorter', sent)

    def test_a_hook_with_a_made_up_number_is_not_offered(self):
        r, _ = self.ask({'hooks': ['I made 50000 euros.', 'I quit with 3 clients.', 'In this video I tell you why.'], 'rest': 'Then.'}, 'quit with 3 clients')
        self.assertEqual(r['hooks'], ['I quit with 3 clients.'])

    def test_the_example_reaches_the_writer_as_form_only(self):
        form = {'opening': 'names the result', 'beats': ['admits a mistake', 'shows the way out'], 'ending': 'stops on the result', 'pace': 'short', 'duration': 40}
        with mock.patch.object(ai, 'claude_json', return_value={'rest': 'Go.'}) as m: prompter.script({}, 'idea', form=form)
        sent = '\n'.join(m.call_args[0][1]); self.assertIn('2. shows the way out', sent); self.assertIn('about 92 words', sent)


class Take(unittest.TestCase):
    def make(self, path, args):
        """2 s black, then white with a tone from that same moment; the sound starts half a second after the picture."""
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', "color=black:s=180x320:r=30:d=2,format=yuv420p[a];color=white:s=180x320:r=30:d=2,format=yuv420p[b];[a][b]concat,select='mod(n\\,7)'",
                        '-itsoffset', '0.5', '-f', 'lavfi', '-i', "aevalsrc='0.5*sin(2*PI*440*t)*gte(t,1.5)':s=48000:d=3.5", '-fps_mode', 'vfr', *args, path], check=True)

    def measure(self, video, audio):
        v = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', video, '-vf', 'scale=2:2,format=gray', '-f', 'rawvideo', '-'], capture_output=True).stdout, np.uint8).reshape(-1, 4).mean(1)
        a = np.abs(np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', audio, '-ac', '1', '-ar', '48000', '-f', 'f32le', '-'], capture_output=True).stdout, np.float32))
        return int(np.argmax(v > 128)) / 30, int(np.argmax(a > .1)) / 48000

    def test_picture_and_sound_stay_together(self):
        for name, args in (('a.webm', ['-c:v', 'libvpx', '-deadline', 'realtime', '-c:a', 'libopus']),
                           ('b.mp4', ['-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', '-movflags', 'frag_keyframe+empty_moov'])):
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                src = os.path.join(td, name); self.make(src, args)
                out = prompter.tidy(src); self.assertNotEqual(out, src); self.assertFalse(os.path.exists(src))
                self.assertEqual(media.video_info(out)['avg_frame_rate'], '30/1')
                snd = media.extract_audio(out, os.path.join(td, 'v.m4a')); v, a = self.measure(out, snd)
                self.assertAlmostEqual(v, 2.0, delta=.07); self.assertAlmostEqual(v, a, delta=.05)

    def test_unreadable_recording_is_left_alone(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'x.mp4'); 
            with open(p, 'wb') as f: f.write(b'nope')
            self.assertEqual(prompter.tidy(p), p); self.assertEqual(os.listdir(td), ['x.mp4'])

    def test_only_our_recordings(self):
        self.assertTrue(prompter.is_take('postmade-take-20261226.mp4')); self.assertFalse(prompter.is_take('IMG_1.MOV')); self.assertFalse(prompter.is_take(None))


class Edit(unittest.TestCase):
    def test_script_reaches_the_edit(self):
        with mock.patch.object(ai, 'claude_json', return_value={}) as m: talkinghead._ask({}, [{'w': 'Hi', 's': 0, 'e': 1}], [], '', script='Hi there')
        self.assertTrue(any('THE SCRIPT HE READ FROM' in p and 'Hi there' in p for p in m.call_args[0][1]))

    def test_screenshot_asked_for_before_the_script_reaches_the_edit(self):
        def sent(**k):
            with mock.patch.object(ai, 'claude_json', return_value={}) as m: talkinghead._ask({}, [{'w': 'Hi', 's': 0, 'e': 1}], [], '', script='Hi there', **k)
            return '\n'.join(m.call_args[0][1])
        self.assertIn('show notion.com', sent(screens=True, idea='my tools, show notion.com'))
        self.assertNotIn('show notion.com', sent(screens=False, idea='my tools, show notion.com'))
        self.assertNotIn('BEFORE THE SCRIPT', sent(screens=True, idea='Hi there'))

    def test_reel_waits_for_the_recording(self):
        db.put('library', 'tk1', {'name': 'postmade-take-1.mp4', 'status': 'working'}); db.put('items', 'ti1', {'log': []})
        self.addCleanup(db.delete, 'library', 'tk1'); self.addCleanup(db.delete, 'items', 'ti1')
        def later(_): db.update('library', 'tk1', status='error')
        with mock.patch.object(jobs.time, 'sleep', side_effect=later) as s, self.assertRaisesRegex(ai.AIError, 'could not be processed'):
            jobs._create_talkinghead('ti1', {}, {'clip': {'clip_id': 'tk1'}})
        self.assertEqual(s.call_count, 1)


if __name__ == '__main__': unittest.main()
