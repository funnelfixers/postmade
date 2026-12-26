"""Per-slide grade stays neutral by default and matches the live preview."""
import json
from pathlib import Path
import shutil
import subprocess
import unittest
import numpy as np
from app.engine import slide_adjust as grade


class SlideAdjustTests(unittest.TestCase):
    def test_normalization_and_neutral(self):
        a = np.array([[[.1, .2, .3], [.8, .9, 1.]]], np.float32)
        self.assertIs(grade.apply(a, None), a)
        self.assertIs(grade.apply(a, {'b': 0}), a)
        self.assertEqual(grade.normalize({'b': 7, 'c': -6, 's': float('nan'), 'w': 'bad', 'hi': .1234, 'unknown': 1}), {'b': 1., 'c': -1., 'hi': .123})
        self.assertEqual(grade.normalize('bad'), {})

    def test_adjustments_and_bounds(self):
        a = np.array([[[.15]*3, [.5]*3, [.85]*3]], np.float32)
        bright = grade.apply(a, {'b': .75})
        self.assertTrue(np.all(bright > a))
        sh = grade.apply(a, {'sh': 1}) - a
        hi = grade.apply(a, {'hi': 1}) - a
        self.assertGreater(sh[0, 0, 0], sh[0, 2, 0])
        self.assertGreater(hi[0, 2, 0], hi[0, 0, 0])
        self.assertTrue(np.all(grade.apply(a, {'b': -1}) < a))
        warm = grade.apply(a, {'w': 1})
        self.assertGreater(warm[0, 1, 0], warm[0, 1, 2])
        extreme = grade.apply(a, dict.fromkeys(grade.KEYS, 1))
        self.assertTrue(np.all((0 <= extreme) & (extreme <= 1)))
        np.testing.assert_array_equal(a, np.array([[[.15]*3, [.5]*3, [.85]*3]], np.float32))

    @unittest.skipUnless(shutil.which('node'), 'node is required for browser math parity')
    def test_editor_curve_and_matrix_match_render(self):
        src = (Path(__file__).resolve().parents[1] / 'app/static/editor.js').read_text()
        js = src[src.index('function cAdjCurve('):src.index('const cHasAdj')]
        for a in ({'b': .64, 'c': -.2, 's': .8, 'w': .4, 'hi': .8, 'sh': -.6}, dict.fromkeys(grade.KEYS, -1), dict.fromkeys(grade.KEYS, 1), {}):
            raw = subprocess.check_output(['node', '-e', 'const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));'+js+'const a='+json.dumps(a)+';console.log(JSON.stringify([cAdjCurve(a),cAdjMatrix(a)]));'])
            curve, m = json.loads(raw)
            np.testing.assert_allclose(curve, grade.curve(a), atol=1e-7)
            expected = np.eye(4, 5); expected[:3, :3] = grade.matrix(a)
            np.testing.assert_allclose(np.array(m).reshape(4, 5), expected, atol=1e-7)

    @unittest.skipUnless(shutil.which('node'), 'node is required for canvas pixel parity')
    def test_canvas_pixels_are_non_destructive_and_match_every_slider(self):
        src = (Path(__file__).resolve().parents[1] / 'app/static/editor.js').read_text()
        js = src[src.index('function cAdjCurve('):src.index('const cHasAdj')]
        js += src[src.index('function cGradePixels('):src.index('function cGradeFallback(')]
        # Mid-tones, coloured pixels, highlights and shadows; all controls incl. mixed extreme values.
        original = np.array([[12, 12, 12, 255], [64, 80, 120, 255], [128, 128, 128, 255], [220, 210, 180, 255], [250, 250, 250, 255]], np.uint8)
        variants = [{k: v} for k in grade.KEYS for v in (-1, 1)] + [{'b': .75, 'sh': -.6, 'hi': .6, 'w': .4, 's': -.2, 'c': .6}, {}]
        for a in variants:
            raw = subprocess.check_output(['node', '-e', 'const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));'+js+'const before=new Uint8ClampedArray('+json.dumps(original.flatten().tolist())+');const out=new Uint8ClampedArray(before.length);cGradePixels(before,out,'+json.dumps(a)+');console.log(JSON.stringify([Array.from(before),Array.from(out)]));'])
            before, after = json.loads(raw)
            np.testing.assert_array_equal(np.array(before).reshape(-1,4), original)
            after = np.array(after).reshape(-1,4)
            expected = grade.apply(original[:,:3].astype(np.float32)/255, a)*255
            np.testing.assert_allclose(after[:,:3], expected, atol=.51)
            np.testing.assert_array_equal(after[:,3], original[:,3])
            if a:
                self.assertTrue(np.any(after[:,:3] != original[:,:3]), a)

    @unittest.skipUnless(shutil.which('node'), 'node is required for canvas lifecycle test')
    def test_canvas_refresh_cache_and_fallback(self):
        src = (Path(__file__).resolve().parents[1] / 'app/static/editor.js').read_text()
        js = src[src.index('function cAdjValues('):src.index('let cGradeRaf =')]
        harness = r'''
const ADJ = [['b','Brightness'],['c','Contrast'],['s','Saturation'],['w','Warmth']];
const C_ADJ = [...ADJ,['sh','Shadows'],['hi','Highlights']];
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
function fixture(block=false) {
  const img = {complete:true,naturalWidth:1,naturalHeight:1,src:'a.jpg',currentSrc:'a.jpg',style:{filter:''}};
  let draws=0, reads=0, last;
  const ctx={drawImage(){draws++},getImageData(){reads++;if(block)throw Error('readback blocked');return {data:new Uint8ClampedArray([80,90,100,255])}},createImageData(){return {data:new Uint8ClampedArray(4)}},putImageData(data){last=Array.from(data.data)}};
  const cls=new Set();const canvas={classList:{add(x){cls.add(x)},remove(x){cls.delete(x)}},getContext(){return ctx}};
  return {img,canvas,cls, get last(){return last}, get draws(){return draws}, get reads(){return reads}};
}
const assert=require('node:assert/strict');
let x=fixture();cGradeMedia(x.img,x.canvas,{b:.8});assert.ok(x.cls.has('on'));assert.ok(x.last[0]>80);const first=x.last.slice();
cGradeMedia(x.img,x.canvas,{b:-.8});assert.ok(x.last[0]<80);assert.equal(x.reads,1);
cGradeMedia(x.img,x.canvas,{b:.8});assert.deepEqual(x.last,first);assert.equal(x.reads,1);
cGradeMedia(x.img,x.canvas,{});assert.ok(!x.cls.has('on'));assert.equal(x.img.style.filter,'');
x.img.currentSrc='b.jpg';cGradeMedia(x.img,x.canvas,{sh:1});assert.equal(x.reads,2);assert.ok(x.cls.has('on'));
let y=fixture(true);cGradeMedia(y.img,y.canvas,{b:1});assert.ok(!y.cls.has('on'));assert.match(y.img.style.filter,/brightness\(/);assert.ok(!y.img.style.filter.includes('url('));
cGradeMedia(y.img,y.canvas,{b:-1});assert.equal(y.reads,1);assert.ok(y.img.style.filter.startsWith('brightness(0.'));
'''
        # Definitions must be evaluated before the test calls, but the helpers
        # capture their constants lazily, so the shared fixture can follow them.
        subprocess.check_call(['node', '-e', js+harness])
