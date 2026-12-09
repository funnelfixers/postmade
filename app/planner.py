"""All the thinking: clip analysis, reference analysis, concepts, plans, revisions."""
import json, os
from . import ai, db, media, voice

RULES = """WRITING RULES (strict):
- Write in the language of his real posts (see BRAND LANGUAGE), unless the request says otherwise.
- Only use facts from FACTS and from the request. Never invent habits, numbers, results, places or events.
- He is halfway: building towards his ideal life, not living it yet. Never write as if he already has it all.
- No hustle or guru tone. Light, honest, a bit self-mocking. Plain words.
- No AI tells: no 'X beats Y', no 'No X. No Y.', no rule of three lists for rhythm, no clever metaphors, no colon reveals, no em dashes, no engagement bait questions.
- On-screen text is short. Mark exactly one short span per block in lime with *asterisks* (e.g. 'Walking *without my phone*.'). Sentence case unless the example uses all lowercase.
- Never copy another creator's wording, except when the request explicitly says to keep the original text.
- Caption: line 1 is its own hook, then 2-5 short lines in his voice. Max 3 hashtags (prefer the brand's own)."""

def brand_text(b):
    keys = ['concept', 'facts', 'tone', 'pillars', 'dos', 'donts', 'style', 'hashtags']
    out = [f'BRAND LANGUAGE: {b.get("lang") or "English"}'] + [f'{k.upper()}:\n{b.get(k, "")}' for k in keys if b.get(k)]
    return '\n\n'.join(out)

def writer(b):
    """Brand + his voice (real posts, voice card, his corrections) + rules: the shared head of every writing prompt."""
    v = voice.voice_text(b)
    return brand_text(b) + ('\n\n' + v if v else '') + '\n\n' + RULES

# ---------- library ----------
def analyze_clip(sheet_path, dur, kind, note=''):
    sys = ('You catalogue footage for a content creator (a dad building a business). '
           'You get a contact sheet of one clip with time labels.')
    return ai.claude_json(sys, [
        f'Clip type: {kind}. Duration: {dur:.1f}s. Note from Raoul: {note or "-"}',
        ('image', sheet_path),
        'Return {"desc": one plain sentence of what happens, "tags": [5-10 short tags: place, action, mood, people, time of day], '
        '"people": "me|kids|family|others|none", "light": "dark|normal|bright", '
        '"segs": [{"s": start_s, "e": end_s, "use": true/false, "why": "short reason"}] covering the clip (bad = shaky, blurry, black, accidental), '
        '"best": {"s": start_s, "e": end_s}}'], max_tokens=1500, temperature=0.2)

def catalog():
    out = []
    for c in db.all('library'):
        if c.get('status') != 'ready': continue
        out.append({'id': c['id'], 'type': c.get('kind'), 'dur': round(c.get('dur', 0), 1), 'desc': c.get('desc', ''),
                    'tags': c.get('tags', []), 'people': c.get('people'), 'light': c.get('light'),
                    'good': [[s['s'], s['e']] for s in c.get('segs', []) if s.get('use')], 'note': c.get('note', '')})
    return out

# ---------- references ----------
def analyze_reference(ref, folder):
    """ref = download_post() result + scraped meta. Adds 'analysis'."""
    if ref['kind'] == 'reel':
        v = ref['video']; d = media.duration(v); n = min(24, max(8, int(d / 0.5)))
        times = [round(d * (i + 0.5) / n, 2) for i in range(n)]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as ex:   # cut detection decodes the whole reel: do it while the contact sheet is made
            fc = ex.submit(media.cuts, v)
            sp = os.path.join(folder, 'sheet.jpg'); media.sheet(v, sp, times=times, cols=6, w=200, h=356)
            cuts = fc.result()
        res = ai.claude_json('You reverse-engineer Instagram reels precisely so they can be remade shot for shot.', [
            f'Reel duration {d:.2f}s. Measured hard cuts at (s): {cuts}. Original caption: {ref.get("caption", "")[:500]}',
            ('image', sp),
            'Read ALL on-screen text exactly. Return {"summary": what the reel is and why it works, "hook": the first-second hook, '
            '"text_blocks": [{"t0","t1","lines": [exact text lines as shown], "position": "center|upper|lower", "size": "small|medium|large", "case": "lower|sentence|upper"}], '
            '"text_constant": true if one text block stays the whole reel, '
            '"shots": [{"t0","t1","what": short description of the shot}] using the measured cuts, '
            '"pace": "slow|medium|fast", "audio": "music|voiceover|speech|unknown"}'], max_tokens=3000, temperature=0.1)
        res['duration'] = round(d, 3); res['cuts'] = cuts
    else:
        parts = [f'{"Single image post" if ref["kind"] == "photo" else "Carousel"} with {len(ref["slides"])} slides. Original caption: {ref.get("caption", "")[:600]}']
        for i, s in enumerate(ref['slides'][:10], 1): parts += [f'Slide {i}:', ('image', s)]
        parts.append('Read ALL text exactly. Return {"summary": what it is and why it works, "structure": e.g. repetition/sequence/list/story, '
                     '"slides": [{"lines": [exact text lines, keep line breaks], "position": "center|upper|lower", "size": "small|medium|large", "image": "what the photo shows", '
                     '"grid": null or {"cols": n, "rows": n, "tiles": ["what each tile shows, row by row"]} if a photo collage}]}')
        res = ai.claude_json('You reverse-engineer Instagram carousels precisely so they can be remade slide for slide.', parts, max_tokens=3000, temperature=0.1)
    ref['analysis'] = res
    return ref

# ---------- concepts & plans ----------
def concept(brand, text):
    return ai.claude_json('You are Raoul\'s content strategist. Turn his voice braindump into one sharp post concept.\n\n' + writer(brand), [
        f'BRAINDUMP:\n{text}',
        'Return {"title": short working title, "format": "reel|carousel", "role": "SHOW|TEACH|TELL", "hook": on-screen hook, '
        '"idea": 2-3 sentences, "texts": [on-screen lines in order, with one *lime* span each], "shots": [what footage to use or shoot], '
        '"caption": full caption, "hashtags": ["#.."], "missing": what he still needs to shoot or tell, or ""}'], temperature=0.7)

def _ref_text(ref):
    if not ref: return 'No example post. Choose structure yourself following the brand formats.'
    a = ref.get('analysis', {})
    return f'EXAMPLE POST ({ref["kind"]}, {ref.get("url", "")}):\n' + json.dumps(a, ensure_ascii=False)[:6000]

def plan(brand, kind, request, ref=None, exact=False, post=False):
    lib = catalog()
    if not lib: raise ai.AIError('Je library is leeg. Upload eerst wat video\'s en foto\'s bij Library.')
    lib_txt = json.dumps(lib, ensure_ascii=False)
    mode = ('EXACT REMAKE: copy the example exactly in form: same number of blocks/slides, same timing, same layout (a photo collage stays a collage '
            'with the same number of tiles, columns and rows), same text position, size, line breaks and case. '
            'KEEP THE EXAMPLE\'S ON-SCREEN TEXT WORD FOR WORD (same language, no *lime* span unless the original has a coloured word), '
            'unless the request asks for other text: then write that text in Raoul\'s voice, same length and line breaks. '
            'Only the footage changes: pick the library clip that best matches each original shot or photo.') if exact else \
           ('Use the example (if any) as inspiration for format and pacing, then follow the request.')
    sysp = 'You turn requests into exact edit plans for Raoul\'s Instagram, using only his own footage.\n\n' + writer(brand)
    if kind == 'reel':
        a = (ref or {}).get('analysis', {})
        dur = a.get('duration')
        timing = (f'Duration MUST be {dur}s. Use these measured cut times as shot boundaries: {a.get("cuts")}.' if exact and dur else
                  'Duration 8-16s. Cut on a 120 BPM grid: shot boundaries on multiples of 0.5s, mostly 1.0-2.0s shots, text blocks change on multiples of 2.0s.')
        ask = ('Return {"title", "kind": "reel", "dur": seconds, '
               '"shots": [{"t0", "t1", "clip_id": id from LIBRARY, "start": second inside that clip (inside a good segment), "speed": optional [2.2, 0.85] ramp for movement}], '
               '"blocks": [{"t0", "t1", "lines": ["text with one *lime* span"]}], "text_size": "small|medium|large", '
               '"caption", "hashtags": ["#.."], "sound": "type of sound to pick in Instagram (or keep original audio)", "notes": what you changed vs the example}. '
               'Shots must be contiguous from 0 to dur. Mostly moving video; photos (type photo) only as short static inserts. '
               'Do not reuse the same clip moment twice. Keep each block on screen long enough to read (min 1.5s).')
    else:
        ask = ('Return {"title", "kind": "carousel", "slides": [{"clip_id": id from LIBRARY, "t": second in clip, "lines": ["text"], "y": 0.1-0.9 or null} '
               'or {"grid": [{"clip_id", "t"} one per tile, row by row], "cols": 1-4, "rows": 1-4, "lines": [..], "y"} for a photo collage], '
               '"text_size": "small|medium|large", "caption", "hashtags": ["#.."], "notes"}. '
               'Use a different clip moment for every tile. Dark moody frames work best. Max 10 slides.' +
               (' This is a single-image POST like the example: return exactly ONE slide.' if post else ''))
        timing = ''
    return ai.claude_json(sysp, [f'MODE: {mode}', f'REQUEST (Raoul, may be Dutch):\n{request or "-"}', _ref_text(ref), timing,
                                 f'LIBRARY (his footage):\n{lib_txt}', ask], max_tokens=8000, temperature=0.5)

def revise(brand, item, feedback):
    lib_txt = json.dumps(catalog(), ensure_ascii=False)
    sysp = 'You revise an existing edit plan for Raoul\'s Instagram based on his feedback. Change only what the feedback asks.\n\n' + writer(brand)
    return ai.claude_json(sysp, [f'CURRENT PLAN:\n{json.dumps(item["plan"], ensure_ascii=False)}',
                                 f'CURRENT CAPTION:\n{item.get("caption", "")}\nHASHTAGS: {item.get("hashtags", [])}',
                                 f'FEEDBACK (may be Dutch):\n{feedback}', f'LIBRARY:\n{lib_txt}',
                                 'Return the full updated plan in the same JSON schema, including "caption" and "hashtags".'], max_tokens=8000, temperature=0.4)
