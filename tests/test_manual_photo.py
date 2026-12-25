"""A still selected in the editor is not a broken/automatically chosen video."""
import copy
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import diag, jobs
from app.engine import render


class ManualPhotoTest(unittest.TestCase):
    def test_manual_photo_survives_planning_and_render(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, 'photo.mp4')
            out = os.path.join(td, 'render.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                            'color=c=red:s=64x112:r=30:d=4', '-c:v', 'libx264',
                            '-pix_fmt', 'yuv420p', src], check=True)
            photo = {'id': 'photo', 'kind': 'photo', 'file': src, 'dur': 4, 'w': 64, 'h': 112}
            video = {'id': 'video', 'kind': 'video', 'file': 'video.mp4', 'dur': 12, 'w': 64, 'h': 112}
            item = {'id': 'test', 'kind': 'reel', 'plan': {'dur': 6, 'reel_style': {'grade': 'original'},
                    'shots': [{'clip_id': 'photo', 't0': 0, 't1': 6, 'start': 2, 'speed': 2, 'zoom': 1.2}]}}
            with patch.object(jobs, '_clip', side_effect={'photo': photo, 'video': video}.get), \
                 patch.object(jobs.planner, 'catalog', return_value=[{'id': 'video', 'type': 'video'}]), \
                 patch.object(render, 'native_fps', return_value=0):
                edited = dict(copy.deepcopy(item), edited=True)
                ep = jobs.engine_plan(edited)
                shot = ep['shots'][0]
                self.assertEqual(shot['clip'], src)
                self.assertEqual(shot['start'], 0)
                self.assertTrue(shot['still'])
                self.assertNotIn('speed', shot)
                self.assertNotIn('zoom', shot)
                self.assertEqual(render._reserve(shot, 180), 0)
                render._render_shot(shot, 180, 64, 112, 30, out)
                diag.verify_export(out, ep)
                check = diag.measure(out, edited, ep, 1)
                self.assertEqual(check['hitches'], 0)
                self.assertTrue(check['ok'])
                auto = jobs.engine_plan(copy.deepcopy(item))
                self.assertEqual(auto['shots'][0]['clip'], 'video.mp4')
                self.assertNotIn('still', auto['shots'][0])
