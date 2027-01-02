"""One reel with three openings: how the versions are made, what the numbers say and what Cue learns from them."""
import os, tempfile, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
from fastapi.testclient import TestClient
from app import ai, caption, config, db, jobs, main, openings as op, planner, posh_ai, strategy, told

def clip(cid, desc, dur=10): return {'kind': 'video', 'status': 'ready', 'file': f'/x/{cid}.mp4', 'dur': dur, 'desc': desc, 'people': 'me', 'light': 'dark', 'tags': [], 'segs': []}
def shot(cid, t0, t1, **k): return {'clip_id': cid, 't0': t0, 't1': t1, 'start': 1., **k}
def reel(**k):
    return {'title': 'T', 'kind': 'reel', 'status': 'ready', 'version': 3, 'outputs': {'video': 'x'}, 'caption': 'First line.\nMore.', 'hashtags': ['#a'], 'request': {'text': 'my words'}, 'publish': {'status': 'posted'},
            'hooks': [{'name': 'Permission', 'lines': ['One *a*.']}, {'name': 'The Steal', 'lines': ['Two *b*.']}, {'name': 'The Callout', 'lines': ['Three *c*.']}],
            'plan': {'dur': 6, 'shots': [shot('c1', 0, 2, sc=1.2), shot('c2', 2, 4, tr='fade'), shot('c3', 4, 6)], 'blocks': [{'t0': 0, 't1': 2, 'lines': ['One *a*.']}, {'t0': 2, 't1': 6, 'lines': ['Rest *x*.']}]}, **k}

class Base(unittest.TestCase):
    def setUp(self):
        for coll in ('items', 'library', op.COLL):
            for x in db.all(coll): db.delete(coll, x['id'])
        for cid, d in {'c1': 'laptop desk typing', 'c2': 'walking street', 'c3': 'cooking kitchen', 'c4': 'laptop desk coffee', 'c5': 'typing keyboard laptop', 'c6': 'dog beach'}.items(): db.put('library', cid, clip(cid, d))
        self.jobs = []
        self.enterContext(patch.object(jobs, 'enqueue', side_effect=lambda k, i, **kw: self.jobs.append((k, i, kw))))
        self.enterContext(patch.object(jobs, '_start_for', return_value=2.5))
        self.enterContext(patch.object(planner, '_duplicate', return_value=False))
    def start(self, **k):
        db.put('items', 'a', reel(**k)); return op.start('a', {})
    def items(self, t): return [db.get('items', r['item']) for r in t['rows']]

class Making(Base):
    def test_two_versions_with_another_line_and_shot(self):
        t = self.start(); a, b, c = self.items(t)
        self.assertEqual([r['text'] for r in t['rows']], ['One a.', 'Two b.', 'Three c.'])
        self.assertEqual([r['name'] for r in t['rows']], ['Permission', 'The Steal', 'The Callout'])
        self.assertEqual({b['plan']['shots'][0]['clip_id'], c['plan']['shots'][0]['clip_id']}, {'c4', 'c5'})   # same kind of moment, never the dog
        self.assertNotIn('sc', b['plan']['shots'][0])
        for x in (b, c):
            self.assertEqual((x['plan']['shots'][1:], x['plan']['blocks'][1]), (a['plan']['shots'][1:], a['plan']['blocks'][1]))
            self.assertNotIn('publish', x); self.assertNotIn('version', x); self.assertNotIn('outputs', x)
        self.assertEqual((a['plan'], a['version'], a['publish']['status']), (reel()['plan'], 3, 'posted'))
        self.assertEqual([(k, i) for k, i, _ in self.jobs], [('render', b['id']), ('render', c['id'])])
        self.assertIn('First line.', self.jobs[0][2]['write']['note']); self.assertEqual(self.jobs[0][2]['write']['source'], 'my words')

    def test_clips_he_chose_only_change_places(self):
        for k in ({'edited': True}, {'request': {'text': 'x', 'footage_ids': ['c1', 'c2', 'c3']}}):
            _, b, c = self.items(self.start(**k))
            for x in (b, c):
                self.assertEqual(sorted(s['clip_id'] for s in x['plan']['shots']), ['c1', 'c2', 'c3'])
                self.assertEqual([(s['t0'], s['t1']) for s in x['plan']['shots']], [(0, 2), (2, 4), (4, 6)])
                self.assertEqual(x['plan']['shots'][1].get('tr'), 'fade')   # a transition belongs to the place
            self.assertEqual({b['plan']['shots'][0]['clip_id'], c['plan']['shots'][0]['clip_id']}, {'c2', 'c3'})

    def test_nothing_else_to_show_changes_only_the_words(self):
        p = reel()['plan']; p['shots'] = [shot('c6', 0, 6)]
        _, b, _ = self.items(self.start(plan=p)); self.assertEqual((b['plan']['shots'][0]['clip_id'], b['plan']['blocks'][0]['lines']), ('c6', ['Two *b*.']))

    def test_filming_order_stays(self):
        _, b, c = self.items(self.start(request={'text': 'x', 'chrono': True, 'footage_ids': ['c1', 'c2', 'c3']}))
        for x in (b, c): self.assertEqual(x['plan']['shots'], reel()['plan']['shots'])
        self.assertEqual(b['plan']['blocks'][0]['lines'], ['Two *b*.'])

    def test_lines_are_written_when_there_are_none(self):
        r = {'hooks': [{'formula': 3, 'lines': ['Nobody says *this*.']}, {'formula': 20, 'lines': ['You can *stop*.']}, {'formula': 1, 'lines': ['It cost me $900.']}]}
        with patch.object(ai, 'claude_json', return_value=r): t = self.start(hooks=None)
        self.assertEqual([x['name'] for x in t['rows']], ['Approved', 'Nobody Tells You', 'Permission'])
        with patch.object(ai, 'claude_json', return_value={'hooks': []}), self.assertRaises(ai.AIError): self.start(hooks=None)
        self.assertEqual(len(db.all('items')), 3)

    def test_what_cannot_be_tested(self):
        self.assertIsNone(op.why_not(reel()))
        for bad in (reel(kind='carousel'), reel(test={'id': 'x', 'n': 1}), *[reel(plan={**reel()['plan'], **x}) for x in ({'template': 'talkinghead'}, {'narration': {'voice': 'x'}}, {'caption_style': 'cinematic-film'}, {'template': 'daylife'}, {'text_layout': 'scattered'}, {'blocks': []})]):
            self.assertTrue(op.why_not(bad))

    def test_a_version_may_tell_the_same_story(self):
        t = self.start(cap_story={'core': 'why I stopped', 'evidence': 'my own words here'}); b = t['rows'][1]['item']
        db.put('items', 'old', {'kind': 'reel', 'status': 'ready', 'title': 'Old', 'caption': 'Something from before.', 'created': 1})
        self.assertEqual([p['title'] for p in told.posts(b)], ['Old']); self.assertEqual(caption._recent(b), ['Something from before.'])
        self.assertEqual([p['title'] for p in told.posts('a')], ['Old'])
        self.assertEqual([p['title'] for p in told.posts('new')], ['T', 'Old'])   # for the next post the test is one post

    def test_versions_are_one_post(self):
        t = self.start(); b = self.items(t)[1]; db.update('items', b['id'], status='ready', publish={'status': 'posted', 'at_done': __import__('time').time()})
        items = db.all('items')
        self.assertEqual(len(posh_ai.recent_posts(items)), 1); self.assertEqual(planner.recent_use()['c2'], 1)
        self.assertEqual(planner.reel_history(items)['c2']['recent_reels'], 1); self.assertNotIn(b['plan']['shots'][0]['clip_id'], planner.reel_history(items))
        self.assertEqual(strategy.summary({}, [db.get('items', b['id'])])['posted'], 0)

class Queue(unittest.TestCase):
    def test_a_new_version_never_blocks_an_edit(self):
        with patch.object(jobs, 'Q') as q, patch.object(jobs, 'EQ') as eq, patch.object(db, 'update'):
            jobs.enqueue('render', 'x', write={'source': ''}); jobs.enqueue('render', 'y')
        self.assertEqual((q.put.call_count, eq.put.call_count), (1, 1))

class Numbers(Base):
    def say(self, *nums):
        return op.verdict({'rows': [{'item': i, 'views': v, 'skip': s} for i, (v, s) in enumerate(nums)]})
    def test_verdict(self):
        self.assertEqual(self.say((500, 40), (None, None))['state'], 'waiting')
        self.assertEqual(self.say((500, 40), (20, 90))['state'], 'early')
        self.assertEqual(self.say((800, 60), (900, 40), (700, 55)), {'state': 'clear', 'by': 'skip', 'best': 1})
        self.assertEqual(self.say((150, 45), (150, 40))['state'], 'close')          # chance
        self.assertEqual(self.say((90000, 41), (90000, 40))['state'], 'close')      # real but too small to matter
        self.assertEqual(self.say((3000, None), (900, 30))['state'], 'lean')
        self.assertEqual(self.say((1000, None), (900, None))['state'], 'close')
        self.assertEqual(self.say((200, 0), (200, 0))['state'], 'close')

    def test_api_and_what_cue_learns(self):
        t = self.start(); ids = [r['item'] for r in t['rows']]
        self.assertEqual(op.text_for_writer(), '')
        c = TestClient(main.app, base_url='https://testserver'); c.cookies.set('pm', main._sign('ok'))
        put = lambda **b: c.put('/api/openings/' + t['id'], json=b)
        self.assertEqual(put(item='zz', views=1, skip=None).status_code, 404)
        for bad in ({'views': -1}, {'views': '12'}, {'views': True}, {'skip': 101}): self.assertEqual(put(item=ids[0], **bad).status_code, 422)
        put(item=ids[0], views=800, skip=61); put(item=ids[1], views=950, skip=38.5); r = put(item=ids[2], views=700, skip=55).json()
        self.assertEqual((r['verdict']['state'], r['verdict']['best'], r['rows'][1]['skip']), ('clear', ids[1], 38.5))
        said = planner.brand_text({}); self.assertIn('"Two b." (The Steal; opens on: ', said)
        for n in ('950', '38.5', '800'): self.assertNotIn(n, said)
        self.assertNotIn('Two b.', planner.brand_text({}, tests=False))
        self.assertNotIn('Won more than once', said)
        db.delete('items', ids[2]); v = c.get('/api/items/' + ids[0]).json()   # a deleted version keeps its result
        self.assertEqual(([x['gone'] for x in v['openings']['rows']], v['openings']['verdict']['state'], v['can_test']), ([False, False, True], 'clear', False))
        db.put(op.COLL, 'second', {'rows': [{'item': 'q', 'name': 'The Steal', 'text': 'x', 'views': 900, 'skip': 30}, {'item': 'w', 'name': 'Permission', 'text': 'y', 'views': 900, 'skip': 50}]})
        self.assertIn('Won more than once: The Steal.', op.text_for_writer())

    def test_make_over_the_api(self):
        c = TestClient(main.app, base_url='https://testserver'); c.cookies.set('pm', main._sign('ok'))
        db.put('items', 'a', reel()); self.assertTrue(c.get('/api/items/a').json()['can_test'])
        r = c.post('/api/items/a/openings'); self.assertEqual((r.status_code, len(r.json()['rows'])), (200, 3))
        self.assertEqual(c.post('/api/items/a/openings').status_code, 409)
        db.put('items', 'b', reel(status='rendering')); self.assertEqual(c.post('/api/items/b/openings').status_code, 409)

if __name__ == '__main__': unittest.main()
