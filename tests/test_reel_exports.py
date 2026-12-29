import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from app import reel_exports


def run(*args):
    return subprocess.check_output(args)


def streams(path):
    return json.loads(run('ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)))['streams']


class ReelExports(unittest.TestCase):
    def test_metadata_does_not_invent_song_offset(self):
        m = reel_exports.music_details({'id':'42','song':'Example','artist':'Artist'}, source_code='ABC', rendered=True)
        self.assertEqual(m['instagram_url'], 'https://www.instagram.com/reels/audio/42/')
        self.assertEqual(m['source_url'], 'https://www.instagram.com/reel/ABC/')
        self.assertEqual(m['excerpt_start_seconds'], 0)
        self.assertIsNone(m['track_start_seconds'])
        self.assertIsNone(reel_exports.music_details({'id':'track|artist'})['instagram_url'])
        self.assertIsNone(reel_exports.music_details({'id':'42'})['excerpt_start_seconds'])

    def test_full_export_preserves_every_video_frame_and_audio_length(self):
        with tempfile.TemporaryDirectory() as d:
            video, music, full, mixed, audio, legacy = [str(Path(d)/x) for x in ('base.mp4','music.m4a','full.mp4','mixed.mp4','only.m4a','legacy.m4a')]
            # 31 frames deliberately ends on a fractional millisecond. Short music must not truncate video.
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=64x64:r=30', '-f','lavfi','-i','sine=frequency=440:duration=1.033333333', '-frames:v','31','-c:v','libx264','-c:a','aac',video],check=True)
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=800:duration=0.4','-c:a','aac',music],check=True)
            for voice, target in [(False,full),(True,mixed)]:
                self.assertTrue(reel_exports.mux(video,music,target,voice=voice))
                v,a=streams(target)
                self.assertEqual(int(v['nb_frames']),31)
                self.assertAlmostEqual(float(a['duration']),31/30,delta=.035)
                # Packet hashes verify video stream-copy, independent of muxing order.
                def video_hash(p):
                    return run('ffmpeg','-v','error','-i',p,'-map','0:v:0','-c','copy','-f','hash','-')
                self.assertEqual(video_hash(video),video_hash(target))
            self.assertTrue(reel_exports.music_only(music,video,audio))
            self.assertTrue(reel_exports.extract_rendered_audio(full,legacy))
            for target in (audio, legacy):
                ss=streams(target); self.assertEqual([x['codec_type'] for x in ss],['audio'])
                self.assertAlmostEqual(float(ss[0]['duration']),31/30,delta=.035)

    def test_mix_is_validated_and_legacy_levels_preserved(self):
        self.assertEqual(reel_exports.audio_mix(voice=True)['music'], .15)
        self.assertEqual(reel_exports.audio_mix()['music'], 1)
        self.assertEqual(reel_exports.audio_mix({'music': -1, 'voice': 4, 'fade_in': float('nan'), 'start': 12}) ,
                         {'music': 0, 'voice': 1, 'fade_in': 0, 'fade_out': 0, 'start': 12, 'end': 0, 'delay': 0})

    def test_music_offset_delay_and_trim_preserve_picture(self):
        import array
        with tempfile.TemporaryDirectory() as d:
            base, tone, out = [str(Path(d)/x) for x in ('base.mp4','tone.m4a','mixed.mp4')]
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=blue:s=64x64:r=30:d=3','-c:v','libx264',base],check=True)
            # First second silent; the following seconds contain a test tone.
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=800:duration=2','-af','adelay=1000:all=1','-c:a','aac',tone],check=True)
            self.assertTrue(reel_exports.mux(base,tone,out,mix={'start':1,'end':2,'delay':.5,'music':.5,'fade_in':.2,'fade_out':.2}))
            self.assertEqual(int(streams(out)[0]['nb_frames']),90)
            pcm = array.array('f',run('ffmpeg','-v','error','-i',out,'-map','0:a:0','-ac','1','-ar','8000','-f','f32le','-'))
            def rms(a,b):
                values = pcm[int(a*8000):int(b*8000)]
                return (sum(x*x for x in values)/len(values))**.5
            self.assertLess(rms(.05,.4), .002)
            self.assertGreater(rms(.85,1.1), .025)
            self.assertLess(rms(1.7,2.5), .002)
            self.assertLess(rms(.51,.56), rms(.85,1.1))

if __name__ == '__main__': unittest.main()
