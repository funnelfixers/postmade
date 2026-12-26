"""Explicit text-only reference reuse; separate from visual inspiration and music."""
import re

_COPY = re.compile(r'\b(?:neem|nemen|overneem|overnemen|kopieer\w*|copy|reuse|keep|retain|behoud|gebruik|use|laat)\b', re.I)
_TEXT = re.compile(r'\b(?:tekst\w*|woorden|woord\w*|zinnen|copy|wording|lines?|text|words?|captions?)\b', re.I)
_EXACT = re.compile(r'\b(?:letterlijk|exact\w*|precies|zelfde|dezelfde|ongewijzigd|verbatim|identical|unchanged|word.for.word|1\s*[:\-]\s*1|over)\b', re.I)
_NEG = re.compile(r'\b(?:niet|geen|not|don.t|never)\s+(?:(?:letterlijk|exact|dezelfde|zijn|haar|the)\s+)*(?:overnemen|kopieer\w*|copy|reuse|keep|tekst\w*)\b|\b(?:eigen woorden|own words|herschrijf|rewrite|paraphrase)\b|\b(?:tekst\w*|woorden|text|wording)\s+(?:niet|not)\b', re.I)


def requested(text):
    """Explicit requests including Dutch follow-up: 'Jawel neem zijn teksten over'."""
    return bool(_TEXT.search(text) and _COPY.search(text) and (_EXACT.search(text) or re.search(r'\b(?:kopieer\w*|copy|overnemen)\b', text, re.I)) and not _NEG.search(text))


def rows(reference):
    """Return the complete ordered readable source lines; never reconstruct missing text."""
    if not reference:
        return None
    if reference.get('kind') in ('carousel', 'photo'):
        slides = reference.get('slides') or []
        if not reference.get('complete') or len(slides) != reference.get('slide_count') or not 1 <= len(slides) <= 20:
            return None
        if any(s.get('status') not in ('image', 'video_frames') or s.get('text_status') not in ('readable', 'none') or s.get('index') != i for i, s in enumerate(slides, 1)):
            return None
        source = [s.get('text_lines') for s in slides]
    elif reference.get('kind') == 'reel':
        if reference.get('text_complete') is False:
            return None
        source = [b.get('lines') for b in reference.get('text_blocks') or []]
        if not 1 <= len(source) <= 24:
            return None
    else:
        return None
    if not all(isinstance(row, list) and all(isinstance(line, str) and line.strip() and len(line) <= 1200 for line in row) for row in source):
        return None
    return source if any(source) else None


def apply(plan, kind, locked):
    """Writer may choose visuals, layout and timing but must not alter locked text."""
    key = 'slides' if kind == 'carousel' else 'blocks'
    parts = plan.get(key) or []
    if len(parts) != len(locked):
        raise ValueError(f'Could not preserve all {len(locked)} requested text {key}. Please retry.')
    for part, lines in zip(parts, locked):
        part['lines'] = list(lines)
        part.pop('ls', None)  # previous line-size guesses may not match the locked line count
        part.pop('layers', None)  # do not add invented copy in extra overlays
    return plan
