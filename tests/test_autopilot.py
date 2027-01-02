"""Autopilot: outliers become proposals on his posting days; nothing is made before he approves and adds footage."""
import time, unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import autopilot as ap, config, db, inspo, instagram, jobs, main, text_layout, told

REF = {'kind': 'reel', 'url': 'u', 'music': None, 'analysis': {'duration': 8, 'audio': 'music', 'cuts': [2, 4],
       'text_blocks': [{'t0': 0, 't1': 4, 'lines': ['one', 'two']}, {'t0': 4, 't1': 8, 'lines': ['three']}]}}
WRITTEN = {'title': 'Late nights', 'take': 'Building after work.', 'lines': ['I build / at *night*', 'nobody *sees* it'], 'shots': ['Hands on the keyboard'], 'ask': 'Since when?'}

def post(code, **kw):
    return {'code': code, 'url': f'https://www.instagram.com/reel/{code}/', 'owner': 'maker_' + code, 'kind': 'reel', 'outlier': True, 'x': 5.0, 'views': 90000,
            'age_h': 48, 'score': 3, 'fit': 8, 'format': 'text_on_screen', 'dur': 8, **kw}


class Autopilot(unittest.TestCase):
    def setUp(self):
        self.keep = {c: db.all(c) for c in (ap.COLL, 'items', 'library', 'settings')}
        for c, rows in self.keep.items():
            for r in rows: db.delete(c, r['id'])
        db.put('settings', 'brand', {'mix': '60% Build\n40% Life', 'content_strategy_v2': True})
        self.posts = [post(c) for c in 'ABCDEFG']; self.queued = []; self.refs = {}
        def claude(system, parts, **kw):
            if 'choose which proven' in system: return {'picks': [{'code': p['code'], 'pillar': 'Build' if i % 2 == 0 else 'Life'} for i, p in enumerate(ap.candidates())]}
            self.prompt = '\n'.join(str(p) for p in parts); return dict(WRITTEN)
        ps = [patch.object(config, 'APP_PASSWORD', ''), patch.object(config, 'ANTHROPIC_API_KEY', 'x'), patch.object(ap.ai, 'claude_json', side_effect=claude),
              patch.object(inspo, 'feed', lambda: {'posts': self.posts}), patch.object(ap.refs, 'get', side_effect=lambda u: (self.refs.get(ap._code(u), REF), True)),
              patch.object(jobs, 'enqueue', side_effect=lambda k, i, **kw: self.queued.append(i))]
        for p in ps: p.start(); self.addCleanup(p.stop)
        self.client = TestClient(main.app); ap._busy.clear()
        ap.configure({'enabled': True, 'days': [1, 3, 6], 'time': '18:00'})

    def tearDown(self):
        self.client.close()
        for c, rows in self.keep.items():
            for r in db.all(c): db.delete(c, r['id'])
            for r in rows: db.put(c, r['id'], r)

    def act(self, pid, action, **b): return self.client.post(f'/api/autopilot/{pid}/{action}', json=b)
    def video(self, cid, status='ready'): db.put('library', cid, {'kind': 'video', 'status': status, 'file': '/x.mp4', 'dur': 9})

    def test_one_proposal_per_posting_day_and_nothing_made(self):
        self.assertEqual(ap.fill(), 3)
        v = self.client.get('/api/autopilot').json()
        self.assertEqual(len({p['date'] for p in v['posts']}), 3)
        self.assertTrue(all(datetime.fromisoformat(p['date']).weekday() in (1, 3, 6) for p in v['posts']))
        self.assertEqual(v['waiting'], 3); self.assertEqual(self.queued, [])
        self.assertEqual(ap.fill(), 0)   # the week is full

    def test_only_usable_unseen_outliers(self):
        self.posts = [post('A'), post('B', outlier=False), post('C', format='talking_head'), post('D', age_h=24 * 40), post('E', kind='carousel'), post('F', pinned=True), post('G')]
        db.put('items', 'i1', {'title': 't', 'request': {'urls': ['https://www.instagram.com/reel/G/']}})
        self.assertEqual([p['code'] for p in ap.candidates()], ['A'])
        db.put(ap.COLL, 'old', {'code': 'A', 'state': 'skipped'})
        self.assertEqual(ap.candidates(), [])

    def test_talking_example_is_passed_over(self):
        self.refs['A'] = {**REF, 'analysis': {**REF['analysis'], 'audio': 'speech'}}
        self.assertEqual(ap.fill(), 3)
        self.assertNotIn('A', [d['code'] for d in ap._open()])

    def test_looks_per_day_are_capped(self):
        self.posts = [post(f'X{i}') for i in range(20)]
        bad = {**REF, 'analysis': {**REF['analysis'], 'audio': 'speech'}}; self.refs = {p['code']: bad for p in self.posts}
        ap.fill(); n = ap.refs.get.call_count; ap.fill()
        self.assertLessEqual(ap.refs.get.call_count, ap.MAX_LOOKS * 2); self.assertEqual(n, ap.MAX_LOOKS)

    def test_empty_apify_budget_says_so_and_waits(self):
        ap.refs.get.side_effect = instagram.apify_error(402, 'hard limit')
        ap._busy.add('pick'); ap._fill_job()
        v = ap.view(); self.assertIn('Apify credits', v['error']); self.assertFalse(v['working'])
        ap.tick(); self.assertEqual(ap.refs.get.call_count, 1)

    def test_approve_film_make_schedule(self):
        ap.fill(); d = ap._open()[0]; self.video('c1', 'working')
        self.assertEqual(self.act(d['id'], 'film', clip_ids=['c1']).status_code, 409)   # not approved yet
        self.assertEqual(self.act(d['id'], 'approve').status_code, 200)
        self.assertEqual(self.act(d['id'], 'film', clip_ids=['c1']).status_code, 200)
        with patch.object(ap, 'fill'):
            ap.tick(); self.assertEqual(self.queued, [])   # the video is still processing
            self.video('c1'); ap.tick(); ap.tick()
            self.assertEqual(len(self.queued), 1)
            it = db.get('items', self.queued[0]); q = it['request']
            self.assertEqual((q['mode'], q['urls'], q['footage_ids'], q['locked_text']), ('remake', [d['url']], ['c1'], [['I build', 'at *night*'], ['nobody *sees* it']]))
            self.assertEqual(it['pillar'], d['pillar']); self.assertNotIn('publish', it)
            db.update('items', it['id'], status='ready'); ap.tick()
            at = datetime.fromtimestamp(db.get('items', it['id'])['publish']['at'], ap.ZoneInfo(config.TZ))
            self.assertEqual((at.date().isoformat(), at.hour), (d['date'], 18))
            db.update('items', it['id'], publish=None); ap.tick()
            self.assertIsNone(db.get('items', it['id'])['publish'])   # taken off the calendar stays off

    def test_a_broken_video_gives_the_card_back(self):
        ap.fill(); d = ap._open()[0]; self.video('c1', 'working'); ap.approve(d['id']); ap.film(d['id'], ['c1'])
        db.update('library', 'c1', status='error')
        with patch.object(ap, 'fill'): ap.tick()
        d = db.get(ap.COLL, d['id']); self.assertEqual(d['state'], 'approved'); self.assertTrue(d['error'])

    def test_his_changes_are_kept_word_for_word(self):
        ap.fill(); d = ap._open()[0]
        self.assertEqual(self.act(d['id'], 'edit', text='only one line').status_code, 409)
        self.assertEqual(self.act(d['id'], 'edit', text='my own\nlast *line*', take='My first client').status_code, 200)
        d = db.get(ap.COLL, d['id']); self.assertEqual(d['lines'], [['my own'], ['last *line*']])
        self.assertEqual(told.own(ap.request_text(d)), 'My first client')

    def test_cue_brief_is_no_evidence_for_the_caption(self):
        ap.fill(); d = ap._open()[0]
        self.assertEqual(told.own(ap.request_text(d)), ''); self.assertFalse(text_layout.requested(ap.request_text(d)))

    def test_change_by_cue(self):
        ap.fill(); d = ap._open()[0]
        with patch.object(ap.threading, 'Thread') as th: ap.change(d['id'], 'maak het over 3 klanten')
        self.assertEqual(self.act(d['id'], 'approve').status_code, 409)   # busy
        ap._change_job(d, 'maak het over 3 klanten')
        self.assertIn('3 klanten', self.prompt); self.assertEqual(db.get(ap.COLL, d['id'])['wishes'], ['maak het over 3 klanten'])
        self.assertEqual(self.act(d['id'], 'approve').status_code, 200)

    def test_missed_day_moves_and_skip_frees_the_day(self):
        ap.fill(); a, b, _ = ap._open()
        db.update(ap.COLL, a['id'], date=(ap.now().date() - timedelta(days=2)).isoformat())
        with patch.object(ap, 'fill'):
            ap.tick(); self.assertGreaterEqual(db.get(ap.COLL, a['id'])['date'], ap.now().date().isoformat())
            ap.skip(b['id'])
        self.assertIn(b['date'], ap.free_days())

    def test_unsourced_number_is_flagged(self):
        with patch.dict(WRITTEN, lines=['I made / 9000 euro', 'in a *week*']): ap.fill()
        self.assertEqual(ap._open()[0]['check'], ['9000'])

    def test_off_means_nothing_is_picked(self):
        ap.configure({'enabled': False, 'days': [1], 'time': '18:00'}); ap.tick()
        self.assertEqual(ap._open(), []); self.assertEqual(self.client.put('/api/autopilot/settings', json={'enabled': True, 'days': [], 'time': '18:00'}).status_code, 422)


if __name__ == '__main__': unittest.main()
