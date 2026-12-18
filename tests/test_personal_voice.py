import os
import tempfile
import unittest
import wave
from unittest.mock import patch, Mock

from app import config, narration, ai


class PersonalVoiceTests(unittest.TestCase):
    def setUp(self):
        self.p = patch.multiple(config, APP_PASSWORD='test-password', OPENAI_API_KEY='test-openai',
                                ELEVENLABS_API_KEY='test-eleven', ELEVENLABS_VOICE_ID='abc123',
                                ELEVENLABS_MODEL='eleven_multilingual_v2')
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_requires_auth_and_configuration(self):
        self.assertTrue(narration.custom_voice_ready())
        for field in ('APP_PASSWORD', 'ELEVENLABS_API_KEY', 'ELEVENLABS_VOICE_ID', 'OPENAI_API_KEY'):
            with patch.object(config, field, ''):
                self.assertFalse(narration.custom_voice_ready())
                with self.assertRaises(ai.AIError):
                    narration.validate('Hello', narration.CUSTOM_VOICE)
        self.assertEqual(narration.voice_status(), {'custom_ready': True})

    def test_stock_voice_and_cache_compatibility(self):
        import hashlib
        script = 'Hello'
        expected = hashlib.sha256((narration.MODEL+'|'+narration.STYLE_VERSION+'|cedar|'+script).encode()).hexdigest()[:20]
        self.assertEqual(narration.cache_key(script, 'cedar'), expected)
        with patch.object(config, 'ELEVENLABS_API_KEY', ''):
            narration.validate(script, 'cedar')
        key = narration.cache_key(script, narration.CUSTOM_VOICE)
        with patch.object(config, 'ELEVENLABS_VOICE_ID', 'different'):
            self.assertNotEqual(key, narration.cache_key(script, narration.CUSTOM_VOICE))

    def test_dispatch(self):
        with patch.object(narration, '_generate_elevenlabs') as eleven, patch.object(narration, '_generate_openai') as openai:
            narration._generate('Hello', narration.CUSTOM_VOICE, '/tmp/test.wav')
            eleven.assert_called_once_with('Hello', '/tmp/test.wav')
            openai.assert_not_called()
            narration._generate('Hello', 'cedar', '/tmp/test.wav')
            openai.assert_called_once_with('Hello', 'cedar', '/tmp/test.wav')

    def test_elevenlabs_request_and_audio_conversion(self):
        def fake_ffmpeg(args, **kwargs):
            self.assertEqual(kwargs['input'], b'mp3 audio')
            with wave.open(args[-1], 'wb') as f:
                f.setnchannels(1)
                f.setsampwidth(2)
                f.setframerate(24000)
                f.writeframes(bytes(48000))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'test.wav')
            with patch.object(narration.httpx, 'post', return_value=Mock(status_code=200, content=b'mp3 audio')) as post:
                with patch.object(narration.subprocess, 'run', side_effect=fake_ffmpeg):
                    with patch.object(narration.studio, 'meter') as meter:
                        narration._generate_elevenlabs('This is a test.', path)
            self.assertTrue(os.path.isfile(path))
            self.assertFalse(os.path.exists(path+'.tmp'))
            self.assertEqual(post.call_args.args[0], 'https://api.elevenlabs.io/v1/text-to-speech/abc123')
            self.assertEqual(post.call_args.kwargs['headers']['xi-api-key'], 'test-eleven')
            self.assertEqual(post.call_args.kwargs['json']['text'], 'This is a test.')
            self.assertEqual(post.call_args.kwargs['json']['model_id'], 'eleven_multilingual_v2')
            meter.assert_called_once_with('elevenlabs:eleven_multilingual_v2', {'characters': 15})

    def test_error_does_not_expose_provider_payload(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'test.wav')
            with patch.object(narration.httpx, 'post', return_value=Mock(status_code=401, content=b'secret')):
                with self.assertRaises(ai.AIError) as err:
                    narration._generate_elevenlabs('Hello', path)
            self.assertNotIn('secret', str(err.exception))
            self.assertFalse(os.path.exists(path))
