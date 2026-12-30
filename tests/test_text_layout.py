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

    def test_irregular_cloud_has_no_overlaps_and_no_columns(self):
        lines=["I'M A DAD","but I'm also","Overwhelmed","Exhausted","Sleepy","Hungry","Overworked","Tired","Happy","Burnt out","Drained","Still hungry","Dehydrated","Deflated","Tired","Trying","Sore","Lonely","Busy","Cold","Tired","Grateful","Unwell","Tired"]
        slots=text_layout._fallback(lines)
        self.assertEqual(len(slots),len(lines))
        self.assertGreater(len({round(x['x'],1) for x in slots[2:]}),4)
        self.assertGreater(len({round(x['y'],2) for x in slots[2:]}),10)
        for i,a in enumerate(slots):
            aw,ah=text_layout._box(a['lines'][0],a['size'])
            for b in slots[i+1:]:
                bw,bh=text_layout._box(b['lines'][0],b['size'])
                self.assertTrue(abs(a['x']-b['x']) >= (aw+bw)/2-.001 or abs(a['y']-b['y']) >= (ah+bh)/2-.001, (a,b))
        self.assertEqual(slots,text_layout._fallback(lines))

    def test_reflow_existing_layers_keeps_visibility_and_wording(self):
        p={'dur':4,'shots':[{'clip_id':'x','t0':0,'t1':4}], 'blocks':[
          {'t0':0,'t1':2,'lines':["I'M A DAD but I'm also"],'layers':[{'lines':['One'],'x':.25,'y':.2}]},
          {'t0':2,'t1':4,'lines':["I'M A DAD"],'layers':[{'lines':["but I'm also"]},{'lines':['One']},{'lines':['Two']},{'lines':['Three']}]}]}
        self.assertTrue(text_layout.reflow(p))
        self.assertEqual(p['shots'],[{'clip_id':'x','t0':0,'t1':4}])
        self.assertEqual([(b['t0'],b['t1']) for b in p['blocks']],[(0,2),(2,4)])
        self.assertEqual(p['blocks'][0]['col'],'#FFFFFF')
        one=lambda b: next(x for x in b['layers'] if x['lines']==['One'])
        self.assertEqual(one(p['blocks'][0]),one(p['blocks'][1]))
        self.assertCountEqual([x['lines'][0] for x in [p['blocks'][1]]+p['blocks'][1]['layers']],["I'M A DAD","but I'm also","One","Two","Three"])
        self.assertTrue(text_layout.layout_only('Nu zijn het 2 rijen'))
        self.assertTrue(text_layout.layout_only('Pas uitsluitend de tekstlayout kriskras aan'))

if __name__ == '__main__': unittest.main()
