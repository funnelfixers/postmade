import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from app import config, db, diag, footage, jobs, main, timing
from app.engine import render

CUTS = [.033, .1, .6, 1.133, 1.8, 2.833, 3.367, 3.9, 4.167, 4.467, 5.467]


def fixture(cuts=CUTS, dur=6.592, fps=30):
    ref = dict(kind='reel', analysis=dict(cuts=cuts, duration=dur, fps=fps))
    shots = [dict(t0=i*.2, t1=(i+1)*.2, clip_id=str(i), start=0.) for i in range(len(cuts)+1)]
    return dict(id='test', kind='reel', request=dict(mode='remake'), ref=ref,
                plan=dict(shots=shots, dur=dur, blocks=[]), edited=True)


class Cuts(unittest.TestCase):
    def test_same_count_drift_and_old_editor_roundtrip(self):
        for fps in (24,25,30):
            it = fixture([i/fps for i in range(1,151)], 160/fps, fps)
            p = it['plan']
            timing.conform(p, it['ref'], jobs._split_shots)
            for modern in (False, True):
                incoming = [dict(len=max(0 if modern else .2, s['t1']-s['t0'])) for s in p['shots']]
                lengths = timing.editor_lengths(it, incoming, modern)
                self.assertEqual([round(sum(lengths[:i])*fps) for i in range(1,151)], list(range(1,151)))
                self.assertEqual(round(sum(lengths)*fps), 160)

    def test_editor_save_and_intentional_trim(self):
        it = fixture()
        timing.conform(it['plan'], it['ref'], jobs._split_shots)
        it['id'] = db.new_id()
        iid = it['id']
        db.put('items', iid, it)
        self.addCleanup(db.delete, 'items', iid)
        body = dict(shots=[dict(clip_id='clip', len=s['t1']-s['t0']) for s in it['plan']['shots']], timing_v=2)
        client = TestClient(main.app)
        get = db.get
        with patch.object(config, 'APP_PASSWORD', ''), patch.object(jobs.voice, 'learn'), patch.object(db, 'get', side_effect=lambda coll,key: dict(id='clip',status='ready') if coll=='library' else get(coll,key)):
            url = f'/api/items/{iid}/timeline'
            r = client.put(url, json=body)
            self.assertEqual(r.status_code, 200, r.text)
            self.assertTrue(timing.reference_locked(get('items',iid)))
            self.assertEqual([x['t1'] for x in r.json()['plan']['shots'][:-1]], CUTS)
            body['shots'][0]['len'] = .3
            self.assertEqual(client.put(url,json=body).status_code, 200)
            self.assertFalse(timing.reference_locked(get('items',iid)))

    def test_editor_text_position_roundtrip(self):
        it = fixture([], 2)
        it['id'] = db.new_id()
        iid = it['id']
        it['plan']['shots'][0].update(t1=2)
        db.put('items', iid, it)
        self.addCleanup(db.delete, 'items', iid)
        body = dict(shots=[dict(clip_id='clip', len=2)], timing_v=2,
                    blocks=[dict(t0=0, t1=.4, lines=['CENTER'], y=.5),
                            dict(t0=.4, t1=.8, lines=['LEGACY CENTER'], y=None),
                            dict(t0=.8, t1=1.2, lines=['TOP'], y=.25),
                            dict(t0=1.2, t1=2, lines=['BOTTOM'], y=.75)])
        get = db.get
        clip = dict(id='clip', status='ready', file='clip.mp4', dur=5, w=1080, h=1920)
        with patch.object(config, 'APP_PASSWORD', ''), patch.object(jobs.voice, 'learn'), patch.object(db, 'get', side_effect=lambda coll,key: clip if coll=='library' else get(coll,key)):
            r = TestClient(main.app).put(f'/api/items/{iid}/timeline', json=body)
            self.assertEqual(r.status_code, 200, r.text)
            saved = get('items', iid)
            self.assertEqual([b['y'] for b in saved['plan']['blocks']], [.5,.5,.25,.75])
            with patch.object(jobs, '_clip', return_value=clip), patch.object(render, 'reel_fps', return_value=30):
                ep = jobs.engine_plan(saved)
                self.assertEqual([b['y'] for b in ep['blocks']], [.5,.5,.25,.75])
                saved['plan']['blocks'][0]['y'] = None
                self.assertEqual(jobs.engine_plan(saved)['blocks'][0]['y'], .5)
                saved['edited'] = False
                self.assertIsNone(jobs.engine_plan(saved)['blocks'][0]['y'])

    def test_feedback_inserts_and_selected_footage(self):
        it = fixture()
        p = it['plan']
        p['shots'] += [dict(t0=4.5,t1=4.9,clip_id='a'),dict(t0=5,t1=5.5,clip_id='b')]
        ids = [s['clip_id'] for s in p['shots']]
        timing.conform(p,it['ref'],jobs._split_shots,preserve=True)
        footage.constrain(p,[{'id':i} for i in ids],lambda *a:0.)
        self.assertEqual([s['clip_id'] for s in p['shots']], ids)
        self.assertTrue(set(CUTS) <= {s['t1'] for s in p['shots']})
        self.assertEqual(p['dur'],6.6)

    def test_missing_opening_and_bad_inputs(self):
        it = fixture()
        p = it['plan']
        p['shots'].pop()
        timing.conform(p,it['ref'],jobs._split_shots,preserve=True)
        self.assertEqual([s['t1'] for s in p['shots'][:-1]], CUTS)
        self.assertEqual(timing.frames(fixture([0,.033,.034,'bad',None,1])['ref'],1,30),[1])
        self.assertRaises(ValueError,timing.editor_lengths,it,[{'len':float('nan')}],True)

    def test_migration_is_guarded(self):
        it = fixture()
        it.update(status='ready',version=4,check=dict(v=4,ok=False,missing_cuts=CUTS,ref_cuts=11))
        self.assertTrue(timing.legacy_drift(it))
        for kw in [dict(timing_v=2),dict(version=5),dict(publish=dict(status='posted')),
                   dict(custom_timing=True),dict(edited=False),dict(status='rendering')]:
            self.assertFalse(timing.legacy_drift(dict(it,**kw)))

    def test_real_render_and_verification(self):
        it = fixture()
        p = it['plan']
        timing.conform(p,it['ref'],jobs._split_shots)
        with tempfile.TemporaryDirectory() as td:
            paths = [os.path.join(td,name+'.mp4') for name in ('a','b','base','final')]
            for j,path in enumerate(paths[:2]):
                subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=108x192:r=30:d=3',
                                '-vf','negate' if j else 'null','-pix_fmt','yuv420p',path],check=True)
            shots = [dict(s,clip=paths[i%2],gamma=1,original_color=True) for i,s in enumerate(p['shots'])]
            ep = dict(dur=p['dur'],fps=30,shots=shots,blocks=[],reel_style={'grade':'original'})
            render.render_base(ep,paths[2],108,192)
            render.render_reel(ep,paths[3],W=108,H=192,base=paths[2])
            diag.verify_export(paths[3],ep)
            for path in paths[2:]:
                c = diag.measure(path,it,ep,1)
                self.assertTrue(c['ok'],c)
                self.assertEqual((c['frames'],c['seen_cuts']),(198,11))
            self.assertRaises(RuntimeError,diag.verify_export,paths[0],ep)
            self.assertFalse(diag.measure(paths[0],it,ep,1)['ok'])

    def test_static_source_is_not_verified(self):
        it = fixture([.5],1)
        p = it['plan']
        timing.conform(p,it['ref'],jobs._split_shots)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td,'still.mp4')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=96x160:r=30:d=1',path],check=True)
            ep = dict(p,fps=30)
            c = diag.measure(path,it,ep,1)
            self.assertEqual(c['unseen'],[.5])
            self.assertGreater(c['hitches'],0)
            with patch.object(jobs,'ensure_base',return_value=path):
                self.assertFalse(jobs.checked_base(it,ep,1,True)[2]['ok'])   # delivered, with the check saying so

    def test_beat_prefix_repair_keeps_other_edits(self):
        it = fixture([.067,.133,.2,.267,.367,.533,.6,.8,2.233],3)
        it.update(request={'mode':'make'},status='ready',version=3,check=dict(v=3,ok=False))
        p = it['plan']
        p['shots'] = p['shots'][:9]
        p.update(beat_v=4, dur=3.57)
        p['shots'][-2].update(t0=1.4,t1=2.833)
        p['shots'][-1].update(t0=2.833,t1=3.57)
        prefix = timing.legacy_beat_prefix(it)
        self.assertEqual(len(prefix),7)
        timing.restore_prefix(p,prefix)
        self.assertEqual(p['dur'],2.97)
        self.assertEqual(p['shots'][-1]['t0'],2.233)
        self.assertFalse(timing.legacy_beat_prefix(it))

    def test_encoded_frame_selection_and_exceptions(self):
        import numpy as np
        d = np.array([0,5,6,.05,7,5,.02,6,6,4,5,4.])
        with patch.object(diag, 'frame_scores', return_value=(d, [], 0)):
            self.assertEqual(render._moving_frames('file',9),{0,1,2,4,5,7,8,9,10})
        for shot in (dict(sync=True),dict(speed=.5),dict(zoom=[1,1.3]),dict(speed=[1,2])):
            self.assertEqual(render._reserve(shot,20),0)

    def test_real_24fps_master_and_fast_playback(self):
        with tempfile.TemporaryDirectory() as td:
            master = os.path.join(td,'source.mp4')
            proxy = os.path.join(td,'proxy.mp4')
            path = os.path.join(td,'encoded.mp4')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=108x192:r=24:d=5',master],check=True)
            subprocess.run(['ffmpeg','-v','error','-i',master,'-vf','fps=30',proxy],check=True)
            for speed in [1,2]:
                shot = dict(t0=0,t1=1,clip=proxy,start=.255,gamma=1,original_color=True,speed=speed)
                ep = dict(dur=1,fps=30,shots=[shot],blocks=[])
                from contextlib import nullcontext
                with patch.object(render.storage,'original',return_value=nullcontext((master,{}))):
                    render.render_base(ep,path,108,192)
                c = diag.measure(path,dict(id='test',kind='reel',plan=ep),ep,1)
                self.assertTrue(c['ok'],c)
                self.assertEqual(c['frames'],30)

    def test_fractional_duration_and_short_voice_track(self):
        with tempfile.TemporaryDirectory() as td:
            base = os.path.join(td,'base.mp4')
            out = os.path.join(td,'final.mp4')
            voice = os.path.join(td,'voice.wav')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=108x192:r=30','-frames:v','31',base],check=True)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=frequency=300:duration=0.4',voice],check=True)
            ep = dict(dur=1.033,fps=30,blocks=[],shots=[dict(t0=0,t1=1.033)],reel_style={'grade':'original'})
            for track in (None,voice):
                render.render_reel(ep,out,audio=track,W=108,H=192,base=base)
                diag.verify_export(out,ep)
                self.assertEqual(diag.frame_scores(out)[0].size,31)

    def test_motion_repair_skips_static_head_middle_and_tail(self):
        import numpy as np
        d = np.zeros(1800)
        d[300:390] = 4.
        d[310:390:5] = .01
        s = dict(clip='proxy',start=22.,speed=2)
        with patch.object(render,'motion',return_value=d):
            start = render.moving_start(s,14,57,[22.,0.,28.5])
            self.assertTrue(9.9 <= start < 13.,start)
            self.assertNotEqual(start,render.moving_start(s,14,57,[start]))
            d[:] = 0.
            self.assertIsNone(render.moving_start(s,14,57))

    def test_missing_clip_resolved_in_saved_plan_not_only_in_export(self):
        it = fixture([.5],1)
        p = it['plan']
        timing.conform(p,it['ref'],jobs._split_shots)
        def clip(cid):
            return dict(id=cid,kind='video',file=f'{cid}.mp4',dur=8.,w=1080,h=1920) if cid != '0' else None
        with patch.object(jobs,'_clip',side_effect=clip), patch.object(jobs.planner,'catalog',return_value=[dict(id='new')]), patch.object(render,'reel_fps',return_value=30):
            ep = jobs.engine_plan(it)
        self.assertEqual(p['shots'][0]['clip_id'],'new')
        self.assertEqual(ep['shots'][0]['clip'],'new.mp4')
        self.assertEqual(ep['shots'][0]['t1'],.5)

    def test_calm_clip_under_a_long_shot_renders_every_frame(self):
        """2026-12-21: 97 new pictures for a 230-frame shot. ffmpeg 7 returned a 97-frame shot and the whole reel failed."""
        with tempfile.TemporaryDirectory() as td:
            master, proxy, out = (os.path.join(td,x+'.mp4') for x in ('master','proxy','out'))
            # 12 new pictures a second in a 30 fps file
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=108x192:r=12:d=8.1','-vf','fps=30','-pix_fmt','yuv420p',master],check=True)
            subprocess.run(['ffmpeg','-v','error','-i',master,'-c','copy',proxy],check=True)
            shot = dict(t0=0,t1=230/30,clip=proxy,start=0.,original_color=True)
            for m in (None,(master,{})):
                render._render_shot(shot,230,108,192,30,out,m)
                d,_,code = diag.frame_scores(out)
                self.assertEqual((len(d),code),(230,0))
                self.assertGreater(max(d[-20:]),.12)   # still moving at the end, no frozen tail

    def test_padded_shot_keeps_its_length(self):
        with tempfile.TemporaryDirectory() as td:
            clip, out = os.path.join(td,'clip.mp4'), os.path.join(td,'out.mp4')
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=108x192:r=30:d=1','-pix_fmt','yuv420p',clip],check=True)
            render._render_shot(dict(t0=0,t1=2,clip=clip,start=0.,original_color=True),60,108,192,30,out)
            self.assertEqual(len(diag.frame_scores(out)[0]),60)

    def test_frozen_unique_shot_takes_another_library_video(self):
        it = fixture([.5],1)
        it['edited'] = False
        ep = dict(shots=[dict(s,clip=s['clip_id']+'.mp4') for s in it['plan']['shots']])
        clip = lambda cid: dict(id=cid,kind='video',file=cid+'.mp4',dur=8.,desc='desk')
        lib = [dict(id=x,type='video',desc='desk') for x in ('0','1','calm','moving')]
        def start(s,*a,**k): return 1.5 if s['clip'] == 'moving.mp4' else None
        with patch.object(jobs,'_clip',side_effect=clip),patch.object(jobs.planner,'catalog',return_value=lib),patch.object(render,'moving_start',side_effect=start):
            shot = it['plan']['shots'][0]
            it['request']['footage_ids'] = ['0','1']
            self.assertFalse(jobs._replace_frozen(it,ep,shot,15,set()))
            it['request'].pop('footage_ids')
            it['edited'] = True
            self.assertFalse(jobs._replace_frozen(it,ep,shot,15,set()))
            it['edited'] = False
            used = set()
            self.assertTrue(jobs._replace_frozen(it,ep,shot,15,used))
            self.assertEqual((shot['clip_id'],shot['start'],shot['t0'],shot['t1']),('moving',1.5,0.,.2))
            self.assertFalse(jobs._replace_frozen(it,ep,shot,15,used))   # nothing left to try

    def test_calm_clip_is_replaced_and_the_reel_passes(self):
        """The whole path of the failed reel: base, check, repair, check again."""
        with tempfile.TemporaryDirectory() as td:
            for name,src in (('calm','color=gray:s=108x192:r=30:d=6'),('second','testsrc2=s=108x192:r=30:d=6,negate'),('fresh','testsrc2=s=108x192:r=30:d=6')):
                subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',src,'-pix_fmt','yuv420p',os.path.join(td,name+'.mp4')],check=True)
            it = fixture([2.],3)
            it.update(edited=False,id='calm-test')
            it['plan'].update(dur=3.,shots=[dict(t0=0.,t1=2.,clip_id='calm',start=0.),dict(t0=2.,t1=3.,clip_id='second',start=0.)])
            clip = lambda cid: dict(id=cid,kind='video',file=os.path.join(td,cid+'.mp4'),dur=6.,w=108,h=192)
            def engine(item):
                return dict(dur=3.,fps=30,blocks=[],shots=[dict(s,clip=clip(s['clip_id'])['file'],gamma=1,original_color=True) for s in item['plan']['shots']])
            lib = [dict(id=x,type='video') for x in ('calm','second','fresh')]
            real = render.render_base
            with patch.object(config,'OUT',td),patch.object(jobs,'log'),patch.object(jobs,'_clip',side_effect=clip),patch.object(jobs,'engine_plan',side_effect=engine), \
                 patch.object(jobs.planner,'catalog',return_value=lib),patch.object(render,'render_base',side_effect=lambda ep,path: real(ep,path,108,192)):
                ep,_,check = jobs.checked_base(it,engine(it),1,False)
            self.assertTrue(check['ok'],check)
            self.assertEqual([s['clip_id'] for s in it['plan']['shots']],['fresh','second'])

    def test_clips_cue_picked_may_be_replaced_his_own_not(self):
        his = dict(footage_ids=['a','b'])
        self.assertEqual(jobs._his_clips(dict(request=his)),{'a','b'})
        self.assertEqual(jobs._his_clips(dict(request=dict(his,posh=dict(thread='t'),footage_fixed=['b']))),{'b'})
        card = dict(payload=dict(shotlist=[]))
        old = dict(request=dict(his,posh=dict(thread='t',card='c')))
        from app import posh
        with patch.object(posh,'find_card',return_value=card):
            self.assertEqual(jobs._his_clips(old),set())
        with patch.object(posh,'find_card',side_effect=KeyError):
            self.assertEqual(jobs._his_clips(old),{'a','b'})
        it = fixture([.5],1)
        it.update(edited=False,request=dict(mode='make',footage_ids=['0','1'],footage_fixed=['1'],posh=dict(thread='t')))
        ep = dict(shots=[dict(s,clip=s['clip_id']+'.mp4') for s in it['plan']['shots']])
        lib = [dict(id='fresh',type='video')]
        with patch.object(jobs,'_clip',side_effect=lambda c: dict(id=c,kind='video',file=c+'.mp4',dur=8.)),patch.object(jobs.planner,'catalog',return_value=lib),patch.object(render,'moving_start',return_value=1.):
            self.assertFalse(jobs._replace_frozen(it,ep,it['plan']['shots'][1],15,set()))
            self.assertTrue(jobs._replace_frozen(it,ep,it['plan']['shots'][0],15,set()))
        self.assertEqual(it['request']['footage_ids'],['fresh','1'])

    def test_best_attempt_is_delivered_when_nothing_moves(self):
        """2026-12-22: 20, 14 and 11 still frames in his clips failed the whole reel."""
        def run(counts, bad='frozen frames'):
            it = fixture([.5],1); it['edited'] = False
            seen = []
            def measure(path,item,ep,v):
                start = item['plan']['shots'][0]['start']; seen.append(start)
                n = counts[int(start)]
                return dict(ok=not n,bad=[bad] if n else [],hitches=n,hitch_at=[.1],unseen=[])
            def repair(item,ep,check,attempt,*a):
                if attempt >= len(counts): return False
                item['plan']['shots'][0]['start'] = float(attempt); return True
            with patch.object(jobs,'log'),patch.object(jobs,'ensure_base',return_value='base-x.mp4'),patch.object(jobs.diag,'measure',side_effect=measure), \
                 patch.object(jobs,'_repair_moments',side_effect=repair),patch.object(jobs,'engine_plan',side_effect=lambda i: dict(shots=i['plan']['shots'])):
                _,_,check = jobs.checked_base(it,dict(shots=it['plan']['shots']),1,False)
            return it['plan']['shots'][0]['start'], check['hitches']
        self.assertEqual(run([20,14,11]),(2.,11))
        self.assertEqual(run([20,5,11]),(1.,5))    # back to the best one
        self.assertEqual(run([20,0]),(1.,0))
        self.assertRaises(RuntimeError,run,[20,14],'frame count')   # a broken timeline still fails

    def test_static_repeat_fallback_preserves_selection(self):
        it = fixture([.2,.4,.6,.8],1)
        it['edited'] = False   # clips in a reel he edited himself are never swapped
        shots = it['plan']['shots']
        shots[-1]['clip_id'] = shots[0]['clip_id']
        ep = dict(shots=[dict(s,clip=s['clip_id']+'.mp4') for s in shots])
        selected = {s['clip_id'] for s in shots}
        with patch.object(jobs,'_clip',return_value=dict(dur=6)),patch.object(render,'moving_start',return_value=1.5):
            it['request']['footage_ids'] = list(selected)
            self.assertFalse(jobs._replace_repeat(it,ep,shots[-1],6))
            it['request'].pop('footage_ids')
            self.assertFalse(jobs._replace_repeat(it,ep,shots[1],6))
            self.assertTrue(jobs._replace_repeat(it,ep,shots[-1],6))
            self.assertEqual(selected,{s['clip_id'] for s in shots})
            self.assertEqual(shots[-1]['t0'],.8)
            self.assertNotEqual(shots[-1]['clip_id'],shots[-2]['clip_id'])
