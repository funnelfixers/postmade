"""Find where text may go without covering faces, heads or important objects.
Detectors (OpenCV DNN, models in ./models): YuNet faces + YOLOX (COCO) persons/objects.
API:
  cost_map(img_bgr) -> float32 HxW map (0 = free). faces/heads 10, person body 3, key objects 2.
  best_y(cost, text_w, text_h, prefer=0.5, lo=0.10, hi=0.88) -> centre y (0-1). Stays at `prefer` (centre) when that is free. lo/hi = Instagram Reels safe zone (top bar, caption + buttons).
  free_band(cost, lo, hi) -> (top, bottom) fractions of the largest free horizontal band (for big text blocks).
"""
import os, threading, cv2, numpy as np
M = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models')
_face = None; _yolo = None
_net = threading.Lock()   # guards loading the models, and the face net: one DNN net object is not safe to run from two threads at once
KEY = {0: 'person', 15: 'cat', 16: 'dog', 8: 'boat', 63: 'laptop', 66: 'keyboard', 67: 'cell phone', 73: 'book', 62: 'tv', 41: 'cup', 32: 'sports ball', 2: 'car', 4: 'airplane'}

def _yolox_run(blob):
    """The same model and numbers as with OpenCV's DNN module, about 3x faster in onnxruntime, and several threads can use it at once."""
    global _yolo
    with _net:
        if _yolo is None:
            import onnxruntime as ort
            o = ort.SessionOptions(); o.intra_op_num_threads = 2; o.log_severity_level = 3
            _yolo = ort.InferenceSession(os.path.join(M, 't_object_detection_yolox_2022nov.onnx'), o, providers=['CPUExecutionProvider'])
    return _yolo.run(None, {_yolo.get_inputs()[0].name: blob})[0][0]

def _yolox(img):
    h, w = img.shape[:2]; r = min(640 / h, 640 / w)
    pad = np.full((640, 640, 3), 114, np.uint8); rs = cv2.resize(img, (int(w * r), int(h * r))); pad[:rs.shape[0], :rs.shape[1]] = rs
    blob = cv2.dnn.blobFromImage(pad, 1.0, (640, 640), swapRB=False)
    out = _yolox_run(blob)
    grids, strides = [], []
    for s in (8, 16, 32):
        n = 640 // s; yv, xv = np.meshgrid(np.arange(n), np.arange(n), indexing='ij')
        grids.append(np.stack((xv, yv), 2).reshape(-1, 2)); strides.append(np.full((n * n, 1), s))
    g = np.concatenate(grids); st = np.concatenate(strides)
    out[:, :2] = (out[:, :2] + g) * st; out[:, 2:4] = np.exp(out[:, 2:4]) * st
    sc = out[:, 4:5] * out[:, 5:]; cls = sc.argmax(1); conf = sc.max(1)
    keep = conf > 0.35; b = out[keep, :4]; cls = cls[keep]; conf = conf[keep]
    boxes = np.stack([b[:, 0] - b[:, 2] / 2, b[:, 1] - b[:, 3] / 2, b[:, 2], b[:, 3]], 1) / r
    idx = cv2.dnn.NMSBoxes(boxes.tolist(), conf.tolist(), 0.35, 0.5)
    return [(int(cls[i]), float(conf[i]), boxes[i]) for i in np.array(idx).flatten()] if len(idx) else []

def _faces(img):
    with _net: return _faces_(img)

def _faces_(img):
    global _face
    h, w = img.shape[:2]
    if _face is None: _face = cv2.FaceDetectorYN.create(os.path.join(M, 'yunet.onnx'), '', (w, h), 0.6)
    _face.setInputSize((w, h)); _, f = _face.detect(img)
    return [] if f is None else [x[:4] for x in f]

def cost_map(img):
    small = cv2.resize(img, (img.shape[1] * 720 // img.shape[0], 720)) if img.shape[0] > 720 else img
    s = img.shape[0] / small.shape[0]; H, W = img.shape[:2]; c = np.zeros((H, W), np.float32)
    def add(x, y, w, h, v, grow=0.0):
        x0 = int(max(0, (x - w * grow) * s)); y0 = int(max(0, (y - h * grow) * s)); x1 = int(min(W, (x + w * (1 + grow)) * s)); y1 = int(min(H, (y + h * (1 + grow)) * s))
        c[y0:y1, x0:x1] = np.maximum(c[y0:y1, x0:x1], v)
    for k, conf, (x, y, w, h) in _yolox(small):
        if k not in KEY: continue
        if k == 0:
            add(x, y, w, h, 3, 0.03)                       # whole body
            add(x + w * 0.15, y - h * 0.04, w * 0.7, h * 0.22, 10)   # head zone (works from behind too)
        else:
            add(x, y, w, h, 2, 0.03)
    for (x, y, w, h) in _faces(small): add(x, y, w, h, 10, 0.45)
    return c

def best_y(cost, text_w, text_h, prefer=0.5, lo=0.12, hi=0.76):
    H, W = cost.shape; tw = min(W, int(text_w)); th = int(text_h); x0 = (W - tw) // 2
    band = cost[:, x0:x0 + tw].mean(1)
    cs = np.concatenate([[0], np.cumsum(band)])
    best, by = 1e9, prefer
    for yc in np.linspace(lo, hi, 157):
        a = int(yc * H - th / 2); b = a + th
        if a < 0 or b > H: continue
        v = (cs[b] - cs[a]) / th + 0.6 * abs(yc - prefer)   # overlap cost + small pull to centre
        if v < best: best, by = v, yc
    return float(by)

def free_band(cost, lo=0.04, hi=0.96, thr=0.15):
    H = cost.shape[0]; rows = cost.max(1) <= thr
    a0, b0 = int(lo * H), int(hi * H); best = (0, 0, 0); start = None
    for y in range(a0, b0 + 1):
        ok = y < b0 and rows[y]
        if ok and start is None: start = y
        if not ok and start is not None:
            if y - start > best[0]: best = (y - start, start, y)
            start = None
    return best[1] / H, best[2] / H

def subject_luma(img_bgr):
    """Mean luma (0-1) of the subject: faces, else upper half of people; None if no person."""
    small = cv2.resize(img_bgr, (img_bgr.shape[1] * 720 // img_bgr.shape[0], 720)) if img_bgr.shape[0] > 720 else img_bgr
    g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    fs = _faces(small)
    if len(fs): boxes = fs
    else:
        ps = [b for k, c, b in _yolox(small) if k == 0]
        boxes = [(x + w * .15, y, w * .7, h * .5) for (x, y, w, h) in ps]
    vals = [g[int(max(0, y)):int(y + h), int(max(0, x)):int(x + w)].mean() for (x, y, w, h) in boxes if w > 4 and h > 4]
    if not vals: return None   # no person in shot: leave the mood alone (night/empty shots may be dark)
    return float(np.mean(vals))

def lift_gamma(luma, target=0.40, lo=0.62):
    """Gamma exponent (<1 brightens) so the subject reaches `target`; 1.0 when already bright enough."""
    if luma is None or luma >= target or luma <= 0.01: return 1.0
    return float(max(lo, np.log(target) / np.log(luma)))

def center_or_dodge(face, text_w, text_h, margin=40, lo=0.25, hi=0.78, weight=None, home=0.5):
    """House rule (Dec 2026): text sits dead centre (0.5). Only when a face/head is behind the text, move it the smallest step up or down until it is clear.
    When no spot is clear (a block over several shots with faces everywhere): the spot that covers the least face, weighted by how long
    each face is on screen (weight: HxW map, e.g. seconds a head is there), instead of dead centre over someone's face.
    home: another resting height than the centre, for a template whose labels sit higher."""
    H, W = face.shape; tw = min(W, int(text_w + 2 * margin)); x0 = (W - tw) // 2
    rows = (face[:, x0:x0 + tw] >= 10).any(1)
    th = int(text_h + 2 * margin)
    def clear(yc):
        a = int(yc * H - th / 2); b = a + th
        return a >= 0 and b <= H and not rows[a:b].any()
    if clear(home): return home
    for d in np.arange(0.01, 0.4, 0.01):
        for yc in (home + d, home - d):
            if lo <= yc <= hi and clear(yc): return round(float(yc), 3)
    w = weight if weight is not None else (face >= 10).astype(np.float32)
    rc = np.concatenate([[0], np.cumsum(w[:, x0:x0 + tw].max(1))])
    best, by = None, home
    for yc in np.arange(lo, hi + 1e-6, 0.01):
        a = int(yc * H - th / 2); b = a + th
        if a < 0 or b > H: continue
        v = (rc[b] - rc[a]) / max(1.0, float(rc[-1])) + 0.05 * abs(yc - home)
        if best is None or v < best: best, by = v, yc
    return round(float(by), 3)
