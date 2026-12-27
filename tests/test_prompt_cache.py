"""What Claude reads back from its cache: the start of two prompts has to be the same to the letter."""
import json, os, tempfile, unittest
from unittest.mock import patch
os.environ.setdefault('DATA_DIR', tempfile.mkdtemp())
import httpx
from app import ai, caption, config, daylife, db, knowledge, planner, posh, posh_ai, studio, told, voice

BRAND = {'lang': 'English', 'story': 'I sold my shop and build an app now.', 'voice': '- short sentences', 'examples': 'Shipped it. Went home.'}
PLAN = {'blocks': [{'t0': 0, 't1': 3, 'lines': ['It *works*.']}], 'shots': [], 'caption': 'Draft.'}


def prefixes(body):
    """The text up to each cache mark, the way the API compares it: [(text, ttl)]."""
    out, seen = [], ''
    for b in [*(body['system'] if isinstance(body['system'], list) else [{'text': body['system']}]), *body['messages'][0]['content']]:
        seen += '\x00' + b.get('text', '')
        if 'cache_control' in b: out.append((seen, b['cache_control'].get('ttl')))
    return out


class PromptCache(unittest.TestCase):
    def setUp(self):
        for c in ('library', 'items', 'knowledge', 'posh_threads'):
            for x in db.all(c): db.delete(c, x['id'])
        for i in ('c1', 'c2'): db.put('library', i, {'kind': 'video', 'status': 'ready', 'file': '/x.mp4', 'desc': f'clip {i}', 'dur': 4})
        self.sent = []

    def calls(self, *fns, answer=None):
        def post(url, json=None, **k):
            self.sent.append(json); return httpx.Response(200, json={'content': [{'type': 'text', 'text': __import__('json').dumps(answer or {'reply': 'ok', 'cards': []})}], 'stop_reason': 'end_turn', 'usage': {}})
        with patch.object(config, 'ANTHROPIC_API_KEY', 't'), patch.object(ai.httpx, 'post', side_effect=post):
            for f in fns: f()
        return [prefixes(b) for b in self.sent]

    def test_next_message_to_cue_reads_everything_but_the_new_part(self):
        t = posh.create_thread()['id']
        posh.append_message(t, 'a', 'user', 'Ik werkte aan de queue')
        def later():   # he answered, wrote a note, and a post was made with one of the clips
            posh.append_message(t, 'a', 'assistant', 'Waarom?'); posh.append_message(t, 'b', 'user', 'Omdat het vastliep')
            knowledge.create({'text': 'The queue got stuck on Monday', 'use_for_content': True})
            db.put('items', 'p1', {'kind': 'reel', 'status': 'ready', 'title': 'Queue', 'plan': {'shots': [{'clip_id': 'c1'}], 'blocks': [{'lines': ['stuck again']}]}, 'caption': 'x'})
        one, two = self.calls(lambda: posh_ai.reply(BRAND, t), later, lambda: posh_ai.reply(BRAND, t))
        self.assertGreaterEqual(len(one), 3); self.assertLessEqual(len(one), 4); self.assertEqual(one, two)
        self.assertEqual({ttl for _, ttl in one}, {'1h'})
        self.assertIn('clip c2', one[-1][0]); self.assertNotIn('NOW:', one[-1][0])
        rest = '\n'.join(b['text'] for b in self.sent[1]['messages'][0]['content'] if 'cache_control' not in b)
        for x in ('NOW:', '"c1": 1', 'stuck on Monday', 'Omdat het vastliep', 'Queue'): self.assertIn(x, rest)

    def test_calls_with_one_model_start_the_same(self):
        plan = lambda: planner.plan(BRAND, 'reel', 'the queue')
        t = posh.create_thread()['id']; posh.append_message(t, 'a', 'user', 'hoi')
        got = self.calls(lambda: posh_ai.reply(BRAND, t), plan, lambda: planner.revise(BRAND, {'kind': 'reel', 'plan': PLAN}, 'shorter'),
                         lambda: daylife.ask(BRAND, 'my day', [{'id': 'c1'}]))
        self.assertEqual({(p[0][0], p[0][1]) for p in got}, {('\x00' + planner.shared(BRAND), '1h')})

    def test_caption_starts_with_what_the_ghostwriter_read(self):
        got = self.calls(lambda: voice.polish(BRAND, 'reel', json.loads(json.dumps(PLAN)), 'the queue'), answer={'texts': [['It *works*.']]})
        self.sent = []
        cap = self.calls(lambda: caption.write(BRAND, 'reel', json.loads(json.dumps(PLAN)), 'the queue'),
                         answer={'caption': 'It works.', 'evidence': '', 'about': [1]})
        self.assertEqual(got[0], [('\x00' + planner.shared(BRAND), None)]); self.assertEqual(cap[0][0], got[0][0])
        self.assertGreaterEqual(len(cap), 2); self.assertEqual(cap[0], cap[1]); self.assertEqual(len(cap[0]), 3)

    def test_nothing_is_lost_from_the_prompt(self):
        knowledge.create({'text': 'The queue got stuck on Monday', 'use_for_content': True})
        whole = planner.shared(BRAND) + planner.task('queue', new=True)
        for x in planner.writer(BRAND, 'queue', new=True).split('\n\n'): self.assertIn(x, whole)

    def test_an_hour_of_cache_costs_more_than_five_minutes(self):
        studio.local.item = 'hour'
        try:
            with patch.dict(os.environ, MODEL_USD_RATES='{}'):
                studio.meter('claude-sonnet-5-5', {'cache_creation_input_tokens': 300000, 'cache_creation': {'ephemeral_5m_input_tokens': 100000, 'ephemeral_1h_input_tokens': 200000}})
                self.assertAlmostEqual(studio.costs('hour')['estimated_model_usd'], .25 + .8)
        finally: studio.local.item = None


if __name__ == '__main__': unittest.main()
