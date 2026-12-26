"""Non-destructive, per-slide colour correction, after the house photo look.

The 65-point transfer curve and RGB matrix match the editor's canvas pixel correction
(cAdjCurve/cAdjMatrix). Apply to photo pixels before any text is drawn.
"""
import math
import numpy as np

KEYS = ('b', 'c', 's', 'w', 'sh', 'hi')
POINTS = 65


def normalize(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in KEYS:
        try:
            x = float(value.get(key, 0))
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(x):
            continue
        x = round(max(-1., min(1., x)), 3)
        if x:
            result[key] = x
    return result


def curve(adj):
    p = normalize(adj)
    x = np.linspace(0, 1, POINTS)
    y = x ** (2 ** (-p.get('b', 0) * 0.8))
    y = y + p.get('sh', 0) * 0.7 * y * (1 - y) ** 3 + p.get('hi', 0) * 0.7 * y ** 3 * (1 - y)
    y = 0.5 + (y - 0.5) * (1 + p.get('c', 0) * 0.45)
    return np.clip(y, 0, 1)


def matrix(adj):
    p = normalize(adj)
    sat = 1 + p.get('s', 0) * 0.9
    gain = 1 + p.get('w', 0) * np.array([0.13, 0.015, -0.15])
    return ((1 - sat) * np.array([0.2126, 0.7152, 0.0722])[None, :] + sat * np.eye(3)) * gain[:, None]


def apply(a, adj):
    p = normalize(adj)
    if not p:
        return a  # do not change existing renders, even by rounding
    x = np.linspace(0, 1, POINTS)
    a = np.interp(np.clip(a, 0, 1), x, curve(p)).astype(np.float32)
    return np.clip(a @ matrix(p).astype(np.float32).T, 0, 1)
