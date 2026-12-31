"""Per-reel creative direction; manual edits and exact recreations stay untouched."""
from .engine import fontlib

DEFAULTS = {'size': 'medium', 'position': 'center', 'font': 'brand', 'pace': 'natural',
            'zoom': False, 'highlight': False, 'grade': 'brand'}
CHOICES = {'size': ('small', 'medium', 'large'), 'position': ('center', 'upper', 'lower', 'auto'),
           'font': ('brand', 'serif', 'sans', 'blur-medium', 'soft-bold', *fontlib.LIBRARY), 'pace': ('natural', 'slow', 'fast'), 'grade': ('brand', 'original')}
SIZES = {'small': 44, 'medium': 54, 'large': 70}
POSITIONS = {'center': .5, 'upper': .35, 'lower': .65, 'auto': None}


def normalize(value=None):
    if value is None: return dict(DEFAULTS)
    if not isinstance(value, dict): raise ValueError('Invalid reel style')
    out = dict(DEFAULTS)
    for key, choices in CHOICES.items():
        if key in value:
            if value[key] not in choices: raise ValueError('Invalid reel ' + key)
            out[key] = value[key]
    for key in ('zoom', 'highlight'):
        if key in value:
            if not isinstance(value[key], bool): raise ValueError('Invalid reel ' + key)
            out[key] = value[key]
    return out


def apply(plan, options=None):
    """Apply after planning and again after copy polishing, without changing selected clips or timing."""
    if plan.get('template') in ('daylife', 'chat'): return plan   # their own type and layout (daylife.py, chatreel.py)
    style = normalize(options)
    plan['reel_style'] = style
    bold = plan.get('caption_style') == 'cinematic-bold'
    for block in plan.get('blocks') or []:
        block['size'] = round(SIZES[style['size']] * (96 / 54 if bold else 1))
        block['y'] = POSITIONS[style['position']]
        if not style['highlight'] and not bold:
            block['lines'] = [str(line).replace('*', '') for line in block.get('lines') or []]
        # Avoid unrequested visual manipulation. Explicit edits after creation are kept.
        block.pop('fx', None)
    for shot in plan.get('shots') or []:
        shot.pop('zoom', None)
        shot.pop('speed', None)
        if style['zoom']: shot['zoom'] = [1.0, 1.06]
    return plan


def direction(options=None):
    style = normalize(options)
    pace = {'natural': 'Mostly 1.3–2.5 second shots', 'slow': 'Mostly 2.5–4 second shots',
            'fast': 'Mostly 0.7–1.5 second shots'}[style['pace']]
    return (f'CREATIVE DIRECTION: {pace}, subject to the supplied voice/music timing and available footage. '
            'Use natural camera movement, hard cuts, no artificial zoom, speed ramps or repeated shot moments. '
            'Build a story: visual hook, development, then a meaningful final shot/payoff. '
            'Alternate different framings and actions (wide/medium, detail, person, actual screen/result) when relevant footage exists. '
            'Do not alternate near-identical keyboard shots or substitute unrelated video. Match adjacent shots in light and color. '
            'Usually target 7–12 seconds unless the story or audio needs longer. Keep each text phrase readable but avoid holding the same phrase for half the reel; '
            'aim for 2–4 seconds per phrase when not locked to speech, and let the ending complete the thought. '
            + ('Mark one genuinely meaningful word per block when appropriate.' if style['highlight'] else 'No lime accent markup for ordinary captions; keep text white.'))
