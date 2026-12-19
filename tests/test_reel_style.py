import unittest
from app import reel_style

class ReelStyleTest(unittest.TestCase):
    def test_natural_centered_defaults(self):
        p = {'shots': [{'clip_id':'a', 't0':0, 't1':2, 'zoom':[1,1.1],'speed':[3,1]}, {'clip_id':'b', 't0':2,'t1':4}],
             'blocks':[{'t0':0,'t1':2,'lines':['the *boring* part.'],'size':36,'y':.7,'fx':'fish'}]}
        reel_style.apply(p)
        self.assertEqual(p['blocks'][0]['y'], .5)
        self.assertEqual(p['blocks'][0]['size'], 54)
        self.assertEqual(p['blocks'][0]['lines'], ['the boring part.'])
        self.assertNotIn('zoom',p['shots'][0]); self.assertNotIn('speed',p['shots'][0]); self.assertNotIn('fx',p['blocks'][0])
        self.assertEqual([x['clip_id'] for x in p['shots']],['a','b'])
        self.assertEqual([x['t1'] for x in p['shots']],[2,4])
    def test_opt_in_and_idempotence(self):
        p={'shots':[{'clip_id':'a'}], 'blocks':[{'lines':['*hello*']}]}
        o={'size':'large','position':'lower','zoom':True,'highlight':True,'font':'sans','grade':'original'}
        reel_style.apply(p,o); reel_style.apply(p,o)
        self.assertEqual(p['shots'][0]['zoom'],[1,1.06]); self.assertEqual(p['blocks'][0]['y'],.65)
        self.assertEqual(p['blocks'][0]['size'],70); self.assertEqual(p['blocks'][0]['lines'],['*hello*'])
        self.assertEqual(p['reel_style']['font'],'sans'); self.assertEqual(p['reel_style']['grade'],'original')
    def test_validation(self):
        for bad in ({'font':'../../'}, {'zoom':'true'}, {'position':.3}, [], {'grade':True}):
            with self.assertRaises(ValueError): reel_style.normalize(bad)
    def test_special_bold_retains_emphasis(self):
        p={'caption_style':'cinematic-bold','blocks':[{'lines':['really *building*']}], 'shots':[]}
        reel_style.apply(p)
        self.assertEqual(p['blocks'][0]['size'],96)
        self.assertEqual(p['blocks'][0]['lines'],['really *building*'])
        self.assertEqual(p['blocks'][0]['y'],.5)

if __name__ == '__main__': unittest.main()
