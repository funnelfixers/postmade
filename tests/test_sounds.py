import os, shutil, subprocess, tempfile, time, unittest
from unittest.mock import patch

def music(path, bpm=120, dur=12.0):
    """A click track: a short tone on every beat, the kind of steady hit a beat tracker must find."""
    spb = 60 / bpm
    expr = f"if(lt(mod(t,{spb}),0.05),sin(2*PI*880*t),0)*0.8"
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f"aevalsrc='{expr}':s=44100:d={dur}", '-c:a', 'aac', path], check=True)
    return path

def ipost(code, owner, mid, song, artist, views, days=3, original=False, followed=True):
    return {'code': code, 'url': f'https://www.instagram.com/reel/{code}/', 'account': owner if followed else None, 'owner': owner,
            'kind': 'reel', 'caption': '', 'ts': time.time() - days * 86400, 'views': views, 'likes': 10, 'comments': 1, 'dur': 9,
            'pinned': False, 'music': {'id': mid, 'song': song, 'artist': artist, 'original': original}, 'hist': [], 'thumb': None,
            'tags': [] if followed else ['x'], 'fit': 9, 'followers': 2000}

class Sounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import db, inspo, jobs, planner, sounds
        cls.db, cls.inspo, cls.jobs, cls.planner, cls.s = db, inspo, jobs, planner, sounds
        for c in ('accounts', 'inspo', 'sounds', 'trend', 'niche_snd'):
            for d in db.all(c): db.delete(c, d['id'])
        for u in ('anna', 'bram', 'cas'): db.put('accounts', u, {'username': u, 'followers': 5000})
        ps = []
        for u in ('anna', 'bram', 'cas'):   # three normal reels each, so every account has a median
            ps += [ipost(f'{u}{i}', u, '111', 'Old Song', 'Band', 1000, days=40) for i in range(3)]
        ps += [ipost('a1', 'anna', '900', 'Hot Song', 'Singer', 60000), ipost('b1', 'bram', '900', 'Hot Song', 'Singer', 30000),
               ipost('c1', 'cas', '901', 'Calm Song', 'Pianist', 12000),
               ipost('c2', 'cas', '555', 'Original audio', 'cas', 90000, original=True)]   # his own voice-over: not a sound for Raoul
        for p in ps: db.put('inspo', p['code'], p)
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls): shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_candidates_rank_and_filter(self):
        c = self.s.candidates()
        ids = [x['id'] for x in c]
        self.assertEqual(ids[0], '900')          # two niche accounts, best views
        self.assertIn('901', ids)
        self.assertNotIn('555', ids)             # someone's own original audio
        self.assertNotIn('111', ids)             # too few views to prove anything
        self.assertEqual(c[0]['link'], 'https://www.instagram.com/reels/audio/900/')
        self.assertEqual(c[0]['posts'][0][1], 'a1')   # the best reel on it is where the audio comes from

    def test_suggest_without_claude_uses_ranking(self):
        out = self.s.suggest({}, 'ochtendroutine', n=4)
        self.assertEqual([x['id'] for x in out], ['900', '901'])
        self.assertEqual(out[0]['n_accounts'], 2)

    def test_suggest_claude_picks(self):
        with patch.object(self.s, 'fetch_bg'), patch('app.ai.claude_json', return_value={'picks': [{'i': 1, 'why': 'Rustig, past bij je ochtend.'}, {'i': 1}, {'i': 9}]}):
            out = self.s.suggest({}, 'rustige ochtend', n=1)
        self.assertEqual(len(out), 1)
        out2 = None
        with patch.object(self.s, 'fetch_bg'), patch('app.ai.claude_json', return_value={'picks': [{'i': 1, 'why': 'Rustig.'}]}), patch.object(self.s, 'SUGGEST', 1):
            out2 = self.s.suggest({}, 'rustige ochtend', n=1)
        self.assertEqual(len(out2), 1)

    def test_fetch_info_and_beat_plan(self):
        src = music(os.path.join(self.tmp, 'a.mp4'))
        s = next(x for x in self.s.candidates() if x['id'] == '900')
        with patch('app.instagram.fetch', return_value={'audioUrl': 'x'}), \
             patch('app.instagram.download_audio', side_effect=lambda it, folder: shutil.copy(src, os.path.join(folder, 'ref-audio.mp4'))):
            a = self.s.fetch(s)
        self.assertTrue(a and os.path.exists(a))
        self.assertEqual(self.s.ready('900'), a)
        self.assertAlmostEqual(self.db.get('sounds', '900')['dur'], 12.0, delta=0.2)
        inf = self.s.info(a)
        self.assertAlmostEqual(inf['spb'], 0.5, delta=0.03)
        # the planner gets the sound's beats; cuts that land between beats move onto them
        prompt = []
        with patch('app.ai.claude_json', side_effect=lambda sysp, parts, **k: prompt.extend(parts) or {}), \
             patch.object(self.planner, 'catalog', return_value=[{'id': 'c1', 'type': 'video'}]):
            self.planner.plan({}, 'reel', 'x', sound=inf | {'song': 'Hot Song', 'artist': 'Singer'})
        self.assertTrue(any('Hot Song' in str(x) and 'BPM' in str(x) for x in prompt))
        p = {'dur': 14.3, 'shots': [{'t0': 0, 't1': 1.37, 'clip_id': 'a'}, {'t0': 1.37, 't1': 3.12, 'clip_id': 'b'}, {'t0': 3.12, 't1': 14.3, 'clip_id': 'c'}],
             'blocks': [{'t0': 0, 't1': 2.9, 'lines': ['a']}, {'t0': 2.9, 't1': 14.3, 'lines': ['b']}]}
        self.jobs._trim(p, inf['dur'])
        self.assertAlmostEqual(p['dur'], 12.0, delta=0.2); self.assertEqual(p['shots'][-1]['t1'], p['dur'])
        self.jobs._beat_timing(p, a)
        for sh in p['shots'][:-1]:
            off = (sh['t1'] / 0.5) - round(sh['t1'] / 0.5)
            self.assertLess(abs(off) * 0.5, 0.06, sh)   # on a beat (within ~1.5 frames)
        it = {'kind': 'reel', 'sound': {'id': '900'}, 'ref': None}
        self.assertEqual(self.jobs.music_of(it), a)
        self.assertIsNone(self.jobs.music_of({'kind': 'carousel', 'sound': {'id': '900'}}))

    def test_trending_and_niche_tally(self):
        now = time.time()
        self.db.put('trend', 'NL', {'at': now, 'items': [
            self.s._trend_item({'audioId': '777', 'title': 'Viral', 'artist': 'X', 'isTrending': True, 'reelsCount': 200000, 'reelsGrowthPerDay': 9000,
                                'creatorsInSample': 15, 'topReels': [{'reelUrl': 'https://www.instagram.com/reel/TOP1/', 'reelAuthor': 'zz'}]}),
            self.s._trend_item({'audioId': '778', 'title': 'Original audio', 'artist': 'someone', 'isOriginalAudio': True, 'reelsCount': 90000, 'reelsGrowthPerDay': 5})]})
        ts = time.strftime('%Y-%m-%dT%H:%M:%S.000Z', time.gmtime(now - 86400))
        items = [{'ownerUsername': f'maker{i}', 'shortCode': f'h{i}', 'timestamp': ts, 'videoPlayCount': 500,
                  'musicInfo': {'audio_id': '901', 'song_name': 'Calm Song', 'artist_name': 'Pianist'}} for i in range(4)]
        items.append({'ownerUsername': 'offniche', 'shortCode': 'h9', 'timestamp': ts, 'musicInfo': {'audio_id': '901'}})
        self.assertEqual(self.s.tally(items, [f'maker{i}' for i in range(4)]), 4)
        with patch.object(self.s, 'countries', return_value=['NL']):
            c = {x['id']: x for x in self.s.catalog()}
        self.assertIn('777', c); self.assertNotIn('778', c)
        self.assertEqual(c['777']['posts'][0][1], 'TOP1')
        v = self.s.view(c['777'])['trend']; self.assertEqual((v['country'], v['reels'], v['per_day']), ('NL', 200000, 9000))
        for k in ('trend', 'niche_snd'):
            for d in self.db.all(k): self.db.delete(k, d['id'])

    def test_official_track_first_and_from_its_loud_part(self):
        src = os.path.join(self.tmp, 'song.mp4')   # 40 s of quiet intro, then the song
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', "aevalsrc='sin(2*PI*330*t)*if(lt(t,40),0.03,0.6)':s=22050:d=150", '-c:a', 'aac', src], check=True)
        s = {'id': '4242', 'song': 'Big Song', 'artist': 'Band', 'preview': 'https://cdn/song', 'song_dur': 150.0, 'posts': [(0, 'TALK', 'u', 'talker', None, None)]}
        with patch('app.instagram.download', side_effect=lambda url, dst: shutil.copy(src, dst)), patch('app.instagram.fetch') as reel:
            a = self.s.fetch(s)
            reel.assert_not_called()   # never the reel with someone talking when the real song is there
        m = self.db.get('sounds', '4242')
        self.assertTrue(a and m['official']); self.assertLess(abs(m['start'] - 36), 6); self.assertGreater(m['dur'], 90)

    def test_fragment_never_claims_a_start(self):
        src = music(os.path.join(self.tmp, 'frag.mp4'), dur=30.0)
        for sid, full in (('4301', 207.0), ('4302', None), ('4303', 30.0)):
            with patch('app.instagram.download', side_effect=lambda url, dst: shutil.copy(src, dst)):
                self.assertTrue(self.s.fetch({'id': sid, 'song': 'Song', 'artist': 'B', 'preview': 'u', 'song_dur': full, 'posts': []}))
            self.assertEqual(self.db.get('sounds', sid)['start'], 0 if full == 30.0 else None)

    def test_lookup_takes_only_the_exact_sound(self):
        class R:
            status_code = 200
            def json(self): return [{'audioClusterId': '1', 'downloadUrl': 'cover', 'durationSeconds': 9}, {'audioClusterId': '4243', 'downloadUrl': 'real', 'durationSeconds': 200}]
        with patch.object(self.s.config, 'APIFY_TOKEN', 'x'), patch('httpx.post', return_value=R()):
            self.assertEqual(self.s._lookup({'id': '4243', 'song': 'Big Song', 'artist': 'Band'}), ('real', 200))
            self.assertIsNone(self.s._lookup({'id': '4244', 'song': 'Big Song', 'artist': 'Band'}))
            self.assertIsNone(self.s._lookup({'id': '4243', 'song': 'Original audio', 'artist': 'someone'}))

    def test_reel_audio_dropped_unless_a_post_uses_it(self):
        for sid in ('5001', '5002', '5003'):
            open(self.s.path(sid), 'wb').write(b'x' * 3000); self.db.put('sounds', sid, {'sid': sid, 'official': sid == '5003'})
        self.db.put('items', 'it1', {'id': 'it1', 'sound': {'id': '5002'}})
        self.s.drop_reel_audio()
        self.assertEqual([bool(self.s.ready(x)) for x in ('5001', '5002', '5003')], [False, True, True])
        self.db.delete('items', 'it1')

    def test_top_sounds_wait_ready_within_the_daily_limit(self):
        own = [{'id': f'77{i}', 'song': 'S', 'artist': 'A', 'mine': 'reel', 'posts': [(0, 'C', 'u', 'o', None, None)]} for i in range(4)]
        chart = [{'id': '881', 'song': 'S', 'artist': 'A', 'preview': 'p', 'posts': []}, {'id': '882', 'song': 'S', 'artist': 'A', 'posts': [(0, 'C', 'u', 'o', None, None)]}]
        calls = []
        def fetch(s, log=print, free=False):
            if not free: calls.append(s['id'])
            elif s.get('preview'): calls.append('free ' + s['id'])
        with patch.object(self.s.config, 'APIFY_TOKEN', 'x'), patch.object(self.s, 'catalog', return_value=chart), patch.object(self.s, 'mine', return_value=own), \
             patch.object(self.s, 'fetch', side_effect=fetch), patch.object(self.s, 'READY_PAID', 3):
            self.s.prefetch(); self.s.prefetch()
        self.assertEqual(calls, ['770', '771', '772', 'free 881', 'free 881'])   # paid lookups stop at the limit, also on the next open

    def test_unused_free_audio_is_dropped_and_used_audio_stays(self):
        old = self.s.time.time() - self.s.READY_KEEP - 60
        for sid, free in (('5101', True), ('5102', False), ('5103', True)):
            open(self.s.path(sid), 'wb').write(b'x' * 3000)
            self.db.put('sounds', sid, {'sid': sid, 'at': old, **({'free': True} if free else {})})
        self.db.put('items', 'keep5103', {'kind': 'reel', 'sound': {'id': '5103'}})
        with patch.object(self.s.config, 'APIFY_TOKEN', 'x'), patch.object(self.s, 'catalog', return_value=[]), patch.object(self.s, 'mine', return_value=[]):
            self.s.prefetch()
        self.assertEqual([bool(self.s.ready(x)) for x in ('5101', '5102', '5103')], [False, True, True])

    def test_chosen_is_clean(self):
        self.assertIsNone(self.s.chosen({'song': 'x'}))
        c = self.s.chosen({'id': '900', 'song': 'Hot Song', 'artist': 'Singer', 'evil': 'x', 'original': 0})
        self.assertEqual(c['id'], '900'); self.assertNotIn('evil', c); self.assertFalse(c['original'])

if __name__ == '__main__': unittest.main()
