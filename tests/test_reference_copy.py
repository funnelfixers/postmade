import unittest
from app import reference_copy


class ReferenceCopy(unittest.TestCase):
    def test_explicit_followups_in_dutch_and_english(self):
        for text in ('Jawel neem zijn teksten over', 'Neem de tekst letterlijk over', 'Kopieer de woorden', 'Keep the exact text', 'Gebruik dezelfde tekst', 'copy the text', 'Neem de tekst 1:1 over'):
            with self.subTest(text=text): self.assertTrue(reference_copy.requested(text))
        for text in ('Herschrijf de tekst in mijn eigen woorden', 'Neem zijn teksten niet over', 'Gebruik de tekst niet', 'Maak een soortgelijke carousel', 'Analyze the text', 'Do not copy the text'):
            with self.subTest(text=text): self.assertFalse(reference_copy.requested(text))

    def test_order_and_empty_slide_preserved(self):
        src = {'kind':'carousel', 'complete':True, 'slide_count':3, 'slides':[
            {'index':1,'status':'image','text_status':'readable','text_lines':['My routine.', 'Every day!']},
            {'index':2,'status':'image','text_status':'none','text_lines':[]},
            {'index':3,'status':'image','text_status':'readable','text_lines':['Walk — outside.']}]}
        locked = reference_copy.rows(src)
        plan = {'slides':[{'lines':['rewritten'], 'clip_id':str(i)} for i in range(3)]}
        reference_copy.apply(plan,'carousel',locked)
        self.assertEqual([s['lines'] for s in plan['slides']], [['My routine.', 'Every day!'], [], ['Walk — outside.']])
        self.assertEqual([s['clip_id'] for s in plan['slides']], ['0','1','2'])
        src['slides'][2]['text_status']='uncertain'
        self.assertIsNone(reference_copy.rows(src))

    def test_reel_locks_lines_without_touching_timing(self):
        locked = reference_copy.rows({'kind':'reel','text_blocks':[{'lines':['Make time.']},{'lines':['Go outside!']}]})
        plan = {'blocks':[{'t0':0,'t1':2,'lines':['altered']},{'t0':2,'t1':4,'lines':['altered']}]}
        reference_copy.apply(plan,'reel',locked)
        self.assertEqual(plan['blocks'][0],{'t0':0,'t1':2,'lines':['Make time.']})
        self.assertEqual(plan['blocks'][1]['lines'],['Go outside!'])
        with self.assertRaises(ValueError): reference_copy.apply({'blocks':[]}, 'reel', locked)

    def test_missing_source_not_reconstructed(self):
        self.assertIsNone(reference_copy.rows({'kind':'carousel','complete':False,'slide_count':2,'slides':[]}))
        self.assertIsNone(reference_copy.rows({'kind':'reel','text_blocks':[]}))
