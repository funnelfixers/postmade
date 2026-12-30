import unittest
from app import text_layout

class SpatialText(unittest.TestCase):
    def test_scattered_reference_retains_each_label(self):
        lines = ['Heading', 'left', 'right', 'another']
        boxes = [{'x':x,'y':y,'h':h,'w':w,'color':c} for x,y,h,w,c in [
            (.5,.5,.09,.8,'#FFFFFF'),(.27,.2,.04,.3,'#FFFFFF'),
            (.73,.3,.04,.3,'#FFFFFF'),(.6,.65,.04,.4,'#F5E6A7')]]
        ref = {'analysis':{'text_blocks':[{'layout':'scattered','line_boxes':boxes}]}}
        p = {'blocks':[{'lines':lines,'t0':0,'t1':5,'ls':[1,1,1,1]}]}
        self.assertTrue(text_layout.apply(p,ref))
        b=p['blocks'][0]
        self.assertEqual(b['lines'],['Heading'])
        self.assertEqual([x['x'] for x in b['layers']],[.27,.73,.6])
        self.assertEqual([x['y'] for x in b['layers']],[.2,.3,.65])
        self.assertEqual(b['layers'][-1]['col'],'#F5E6A7')
        self.assertEqual((b['t0'],b['t1']),(0,5))
        self.assertEqual(p['reel_style']['font'],'serif')
        self.assertFalse(text_layout.apply(p,ref))

    def test_stacked_caption_unchanged(self):
        p={'blocks':[{'lines':['ordinary','caption'],'t0':0,'t1':2}]}
        self.assertFalse(text_layout.apply(p,{'analysis':{'text_blocks':[{'layout':'stacked'}]}}))
        self.assertEqual(p['blocks'][0]['lines'],['ordinary','caption'])

    def test_explicit_revision_retains_words_and_distributes(self):
        lines=["I’m a dad", "but I’m also", 'Creative', 'Tired', 'Hopeful', 'Building', 'Learning', 'Present']
        p={'blocks':[{'lines':[l],'t0':i,'t1':i+1} for i,l in enumerate(lines)]}
        self.assertTrue(text_layout.apply(p,explicit=text_layout.requested('woorden kris kros in beeld')))
        b=p['blocks'][0]; all_text=[b]+b['layers']
        self.assertCountEqual([t['lines'][0] for t in all_text],lines)
        self.assertGreater(len({t['x'] for t in all_text}),2)
        self.assertEqual(b['t1'],8)
        self.assertEqual(next(t for t in all_text if t['lines']==['but I’m also'])['col'],'#F5E6A7')

if __name__ == '__main__': unittest.main()
