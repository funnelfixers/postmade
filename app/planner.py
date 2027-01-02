"""All the thinking: clip analysis, reference analysis, concepts, plans, revisions."""
import json, os
from . import ai, config, copycheck, db, knowledge, media, memory, results, voice, screentext
from .engine import look
from . import brand_dna, strategy, footage, reel_style, story, told, editorial, text_layout

RULES = """WRITING RULES (strict):
- Write every word of the post (on-screen text, caption, hashtags) in the BRAND LANGUAGE, also when the request, his notes or his example posts are in Dutch. Only another language if the request asks for it. Text that must stay word for word keeps its own language.
- Only use facts from FACTS, approved dated PERSONAL KNOWLEDGE BANK notes when relevant, and from the request. Never invent habits, numbers, results, places or events.
- Where he is in life comes from MY STORY (and FACTS). Never overstate it, never write as if he already has it all, and never reuse a stock framing (e.g. 'halfway there') in every post.
- No hustle or guru tone. Light, honest, a bit self-mocking. Plain words.
- No AI tells: no 'X beats Y', no 'No X. No Y.', no rule of three lists for rhythm, no clever metaphors, no colon reveals, no em dashes, no engagement bait questions.
- On-screen text is short: one sentence per block or slide, max ~7 words, ending with a period (e.g. 'he's focused again.'). Lowercase is fine and suits series.
- Lime is his accent colour: every block or slide gets exactly one short span in lime, marked with *asterisks*, on the word (or two) that carries the point (e.g. 'Walking *without my phone*.'). Never more than one span.
- Never copy another creator's wording, except when the request explicitly says to keep the original text.
- Open on the most specific true moment, quote or surprising detail in the request. Preserve numbers and negations. Never invent dialogue.
- Caption: what this post means to him, told as a small story: one specific true thing (a moment, a choice, a mistake, how he does it) and why it matters to him. Not a summary of the on-screen text and not a stack of loose statements. No why in his words? Then one or two plain sentences, never an invented one.
- Instagram hides everything after about 125 characters behind "... more", so line 1 is the boldest true line. End where the story ends; a question only if it grows out of this exact story.
- Max 3 hashtags (prefer the brand's own), never in the first line.
""" + copycheck.avoid_text() + "\n\n" + copycheck.HOOK_GUIDE + "\n\n" + editorial.GUIDE

HOUSE = """HOUSE STYLE (one look for the whole feed, so every post looks like the same person made it):
- Footage: prefer wide, static shots where he is small in the room or landscape (framing "wide"/"medium", camera "static"), quiet moody light.
  Close handheld selfies only when the moment needs them (talking, a reaction).
- Text: one short sentence, small, centred. Same rhythm across a post.
- A carousel that lists, compares or repeats is a series: every slide uses the SAME sentence template with one word changed. A carousel that tells
  something that happened is not: there every slide is the next step of the story, in its own sentence. Series example
  (e.g. 'he's focused again.' / 'he's training again.' / 'he's eating clean again.'), one sentence per slide.
  The cover (slide 1) may be a bigger two-line headline with the key words in lime ("text_size" stays as is; give that slide "size": 46).
- For a contrast (some vs others, before vs after) use a tweeluik slide: {"grid": [{"clip_id", "t", "lines": ["Some get in shape in 6 months."]},
  {"clip_id", "t", "lines": ["Others take years."]}], "cols": 1, "rows": 2, "lines": []}: one photo on top, one below, each its own sentence."""

# Match the clip selection to the active house look; never substitute an unrelated
# shot purely for its palette or override the user's requested reference/moment.
DARK_CINEMATIC = """DARK CINEMATIC FOOTAGE (active house look overrides older references to Kodak/retro colour in brand notes):
- Prefer a coherent palette across the post: subdued colours, charcoal/neutral backgrounds, warm practical lights, soft overcast daylight.
- Prefer intentional compositions (wide/medium static shots, side light, shadow and a clear subject). A lit face or hands against a dark background is better than an underexposed frame.
- Avoid brightly lit white ceilings, saturated LED rooms, vivid grass/sky, clutter and harsh overhead light when an equally relevant, fresher moody shot exists. Dark metadata alone does not mean cinematic.
- Use indoor/outdoor and light metadata, framing, camera, description and tags together. Keep the story and requested moment first; don't force every daylight shot to look like night.
- Match adjacent shots/tiles in mood and exposure as far as the library allows. Choose a readable, composed opening shot; prioritize natural skin and recognizable action over darkness."""

def cinematic_selection():
    return DARK_CINEMATIC if look.ON and look.style_key() == 'dark' else ''

def shared(b):
    """Who he is and how he writes, the same for every call until he changes it: pass it as ai.claude_json(shared=...), so calls after each
    other read it from the cache. Nothing that depends on the request, the time or his last posts may go in here: that goes in task()."""
    v = voice.voice_text(b)
    return brand_text(b) + ('\n\n' + v if v else '')

def task(query='', new=False):
    """What writer() adds to shared(): the rules, and what differs per post. new: see writer()."""
    return '\n\n'.join(x for x in [RULES, knowledge.text_for_writer(query or ''), told.text() if new else ''] if x)

SHARED_TTL = '1h'   # for the planning model: he comes back to Cue after 1 to 20 minutes, so five minutes is mostly too short

def brand_text(b, knowledge_query=None, tests=True):
    keys = ['concept', 'audience', 'values', 'facts', 'tone', 'pillars', 'dos', 'donts', 'style', 'hashtags']
    out = [f'BRAND LANGUAGE: {b.get("lang") or "English"}']
    if b.get('story'): out.append('MY STORY (in his own words; the source of truth for who he is and where he is now, over older notes):\n' + b['story'])
    if b.get('offer'): out.append('WHAT HE ULTIMATELY WANTS TO OFFER (direction for the arc of his content; mention it only when a post naturally leads there, never as a sales line):\n' + b['offer'])
    out += [f'{k.upper()}:\n{b.get(k, "")}' for k in keys if b.get(k)]
    strategy = brand_dna.guidance(b)
    if strategy: out.append(strategy)
    m = memory.text_for_writer()
    if m: out.append(m)
    if knowledge_query is not None:
        k = knowledge.text_for_writer(knowledge_query)
        if k: out.append(k)
    w = results.text_for_writer()
    if w: out.append(w)
    if tests:
        from . import openings
        t = openings.text_for_writer()
        if t: out.append(t)
    if b.get('private'): out.append('NEVER USE IN CONTENT (names, places, topics he keeps private; never mention them, not even indirectly):\n' + b['private'])
    return '\n\n'.join(out)

def writer(b, query="", new=False):
    """Brand + his voice (real posts, voice card, his corrections) + rules: the shared head of every writing prompt.
    new: this makes a new story, so it also gets what his last posts told. Not for a remake, a revision or words that are fixed."""
    v = voice.voice_text(b); t = told.text() if new else ''
    return brand_text(b, knowledge_query=query or '') + ('\n\n' + v if v else '') + '\n\n' + RULES + ('\n\n' + t if t else '')

# ---------- library ----------
def analyze_clip(sheet_path, dur, kind, note=''):
    sys = ('You catalogue footage for a content creator (a dad building a business). '
           'You get a contact sheet of one clip with time labels.')
    return ai.claude_json(sys, [
        f'Clip type: {kind}. Duration: {dur:.1f}s. Note from Raoul: {note or "-"}',
        ('image', sheet_path),
        'Return {"desc": one plain sentence of what happens, "tags": [5-10 short tags: place, action, mood, people, time of day], '
        '"people": "me|kids|family|others|none", "light": "dark|normal|bright", '
        '"framing": "wide|medium|close" (wide = the person small in the room/landscape), "camera": "static|handheld|selfie", '
        '"segs": [{"s": start_s, "e": end_s, "use": true/false, "why": "short reason"}] covering the clip (bad = shaky, blurry, black, accidental), '
        '"best": {"s": start_s, "e": end_s}}'], max_tokens=1500, temperature=0.2)

_HASH = {}
def _dhash(c):
    """64-bit difference hash of the clip's thumbnail (cached), to spot the same clip uploaded twice."""
    p = os.path.join(config.LIB, f'{c["id"]}.thumb.jpg')
    try: k = (p, os.path.getmtime(p))
    except OSError: return None
    if k not in _HASH:
        import cv2, numpy as np
        im = cv2.imread(p, cv2.IMREAD_GRAYSCALE)
        if im is None: return None
        sm = cv2.resize(im, (9, 8), interpolation=cv2.INTER_AREA).astype(int)
        _HASH[k] = int(''.join('1' if b else '0' for b in (sm[:, 1:] > sm[:, :-1]).flatten()), 2)
    return _HASH[k]

def _duplicate(c, kept):
    h = _dhash(c)
    if h is None: return False
    for o in kept:
        if o.get('kind') != c.get('kind') or abs((o.get('dur') or 0) - (c.get('dur') or 0)) > 0.1: continue
        oh = _dhash(o)   # photos all last 4s, so they need a closer match than videos of the exact same length
        if oh is not None and bin(h ^ oh).count('1') <= (6 if c.get('kind') == 'photo' else 12): return True
    return False

def used_plan(it):
    """The clips of a post: its plan, or what it has picked so far while it is still being written."""
    return it.get('picked') if it.get('status') == 'working' and it.get('picked') else it.get('plan')

def recent_use(n=8):
    """How often each clip appears in his last n made posts, so new posts do not all open on the same footage."""
    from . import studio
    cnt = {}
    made = [i for i in db.all('items') if used_plan(i) and i.get('kind') in ('reel', 'carousel') and not studio.extra_version(i)][:n]
    for it in made:
        plan = used_plan(it)
        ids = {x.get('clip_id') for x in (plan.get('shots') or []) + (plan.get('slides') or [])}
        ids |= {g.get('clip_id') for x in plan.get('slides') or [] for g in (x.get('grid') or [])}
        for i in ids - {None}: cnt[i] = cnt.get(i, 0) + 1
    return cnt

def reel_history(items, aliases=None):
    """Reuse history from saved plans, not a model's memory. Count a clip once per post."""
    from . import studio
    aliases = aliases or {}
    stats = {}
    def entry(cid):
        return stats.setdefault(cid, {'total_uses': 0, 'recent_reels': 0,
                                     'recent_openings': 0, 'last_reel_rank': 999999, 'recent_starts': []})
    reel_rank = 0
    for it in items:
        plan = used_plan(it)
        if not plan or it.get('status') not in ('ready', 'rendering') and plan is not it.get('picked'): continue
        if it.get('kind') not in ('reel', 'carousel') or studio.extra_version(it): continue
        shots = sorted(plan.get('shots') or [], key=lambda s: float(s.get('t0') or 0))
        slides = plan.get('slides') or []
        ids = {x.get('clip_id') for x in shots + slides}
        ids |= {g.get('clip_id') for x in slides for g in (x.get('grid') or [])}
        for cid in {aliases.get(i, i) for i in ids if i}:
            entry(cid)['total_uses'] += 1
        if it['kind'] != 'reel' or not shots: continue
        reel_rank += 1
        reel_ids = {aliases.get(s.get('clip_id'), s.get('clip_id')) for s in shots if s.get('clip_id')}
        for cid in reel_ids:
            e = entry(cid)
            e['last_reel_rank'] = min(e['last_reel_rank'], reel_rank)
            if reel_rank <= 5: e['recent_reels'] += 1
        if reel_rank <= 5:
            opener = shots[0].get('clip_id')
            if opener: entry(aliases.get(opener, opener))['recent_openings'] += 1
            for shot in shots:
                cid = shot.get('clip_id')
                if cid: entry(aliases.get(cid, cid))['recent_starts'].append(float(shot.get('start') or 0))
    return stats


def freshness_key(c, opening=False):
    """Smaller wins: avoid the last five reels, especially their opening shots."""
    return ((c.get('recent_openings', 0) > 0) if opening else False,
            c.get('recent_reels', 0) > 0, c.get('recent_reels', 0),
            c.get('total_uses', 0), -c.get('last_reel_rank', 999999))


def _subject_words(c):
    import re
    # Generic cinematic attributes are not evidence of a matching scene.
    generic = set('video clip footage shot scene camera moody dark light bright normal cinematic static handheld wide medium close person man raoul indoor outdoor indoors outdoors room quiet calm aesthetic slow beautiful standing sitting looking wearing black white morning evening night day background shows visible frame lighting'.split())
    return {w for w in re.findall(r"[^\W\d_]{3,}", ' '.join([str(c.get('desc') or ''), *map(str, c.get('tags') or [])]).lower())
            if w not in generic and w not in {'the', 'and', 'with', 'his', 'her', 'from', 'into', 'while', 'that', 'this', 'een', 'het', 'van', 'met', 'zijn', 'voor', 'naar'}}


def fresher_match(original, candidates, seconds, opening=False):
    """Only substitute a genuinely similar, usable shot. Never rotate in unrelated footage."""
    wanted = _subject_words(original)
    if not wanted: return None
    choices = []
    for c in candidates:
        if c.get('id') == original.get('id'): continue
        if freshness_key(c, opening) >= freshness_key(original, opening): continue
        if float(c.get('dur') or 0) < seconds * 1.3 + 0.3: continue
        if not any(float(b) - float(a) >= seconds * 1.3 + 0.3 for a, b in c.get('good', [])): continue
        if any(original.get(k) and c.get(k) != original[k] for k in ('people', 'light')): continue
        if opening and original.get('framing') and c.get('framing') != original['framing']: continue
        words = _subject_words(c)
        overlap = len(wanted & words)
        similarity = overlap / max(1, len(wanted | words))
        if not (overlap >= 2 and similarity >= 0.20): continue
        choices.append((freshness_key(c, opening), -similarity, -overlap, c['id'], c))
    return min(choices, key=lambda x: x[:-1])[-1] if choices else None


def catalog(selected_ids=None):
    """The library as the planner sees it. The same clip uploaded twice is shown once, so a plan never uses the same footage twice."""
    out = []; kept = []; used = recent_use(); aliases = {}
    records = footage.validate(selected_ids, lambda cid: db.get('library', cid), limit=None) if selected_ids else db.all('library')
    for c in records:
        if not selected_ids and c.get('status') != 'ready': continue
        duplicate = next((o for o in kept if _duplicate(c, [o])), None) if not selected_ids else None
        if duplicate:
            aliases[c['id']] = duplicate['id']; continue
        kept.append(c)
        out.append({'id': c['id'], 'type': c.get('kind'), 'used': used.get(c['id'], 0), 'dur': round(c.get('dur', 0), 1), 'desc': c.get('desc', ''),
                    'tags': c.get('tags', []), 'people': c.get('people'), 'light': c.get('light'), 'framing': c.get('framing'), 'camera': c.get('camera'),
                    'good': [[s['s'], s['e']] for s in c.get('segs', []) if s.get('use')], 'note': c.get('note', ''), **({'calm': True} if c.get('calm') else {})})
    history = reel_history(db.all('items'), aliases)
    for c in out:
        c.update(history.get(c['id'], {'total_uses': 0, 'recent_reels': 0, 'recent_openings': 0,
                                       'last_reel_rank': 999999, 'recent_starts': []}))
    return out

# ---------- references ----------
def text_moments(changes, dur, most=36):
    """Times (s) for a contact sheet that shows every state of quick text: the middle of each, a long state every 0.75s. [] when
    the text hardly changes, or changes too often for one sheet."""
    if len(changes) < 4: return []
    out, edges = [], [0.0] + list(changes) + [dur]
    for a, b in zip(edges, edges[1:]):
        k = max(1, int((b - a) / 0.75)); out += [round(a + (b - a) * (i + 0.5) / k, 2) for i in range(k)]
    return out if len(out) <= most else []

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
        # Words that change faster than the sheet's frame every half second were skipped (2026-12-28: 15 of 20 texts read). With
        # quick text the sheet shows every state of it once.
        try: changes = media.text_changes(v, cuts)
        except Exception as e: print(f'text changes not measured: {type(e).__name__}: {str(e)[:200]}', flush=True); changes = []
        moments = text_moments(changes, d)
        if moments: media.sheet(v, sp, times=moments, cols=6, w=200, h=356)
        measured = f'The on-screen text was measured to change at (s): {changes}. Give one text block per state, with these times as t0 and t1. ' if moments else ''
        ask = lambda read, lines, extra='': ai.claude_json('You reverse-engineer Instagram reels precisely so they can be remade shot for shot.', [
            f'Reel duration {d:.2f}s. Measured hard cuts at (s): {cuts}. Original caption: {ref.get("caption", "")[:500]}',
            ('image', sp),
            measured + read + ' If independent labels are scattered across the frame (not one aligned paragraph), classify as scattered and list each independent label separately, even labels next to each other on the same row. Capture their individual x/y/width/height in line_boxes, excluding app UI and background signs. Return {"summary": what the reel is and why it works, "hook": the first-second hook, '
            '"text_blocks": [{"t0","t1",' + lines + ', "position": "center|upper|lower", "size": "small|medium|large", "case": "lower|sentence|upper", '
            '"y": vertical centre of the text block as a fraction of the frame height (0 top, 1 bottom), '
            '"line_h": height of one text line as a fraction of the frame height (baseline to baseline; for one line: top of capitals to bottom of descenders, times 1.3), '
            '"line_hs": [the same height measured for EACH row in lines, one number per row: rows in a bigger font get a bigger number, so a big word stays big], "layout": "stacked|scattered", "line_boxes": [{"x": normalized horizontal center, "y": normalized vertical center, "w": normalized width, "h": normalized line height, "color": "#RRGGBB"} one per entry in lines, in the SAME order]}], '
            '"text_constant": true if one text block stays the whole reel, '
            '"shots": [{"t0","t1","what": short description of the shot}] using the measured cuts, '
            '"pace": "slow|medium|fast", "audio": "music|voiceover|speech|unknown"}' + extra], max_tokens=12000 if moments else 6000, temperature=0.1)
        try: res = ask('Read ALL on-screen text exactly.', '"lines": [exact text as shown, one entry per row on screen]')
        except ai.AIBlocked:
            # The words on screen are a known quote the AI will not copy out (2026-12-25, reel Dfpxud1KW3t). It then only
            # describes the form; the words are read from the picture itself, because a remake keeps them (Raoul 2026-12-25).
            print(f'reference text not copied by the AI, reading it from the picture ({ref.get("url", "")})', flush=True)
            try: res = ask('Do NOT transcribe, quote or translate any on-screen text or the caption; only describe the form of the text.',
                           '"rows": number of rows on screen, "words": number of words, "role": what this text does (setup, turn, payoff, ...)',
                           ' Describe summary and hook in your own words, without quoting.')
            except ai.AIBlocked: res = {'summary': '', 'hook': '', 'text_blocks': [], 'shots': []}
            try: read = screentext.read(v, res.get('text_blocks'))
            except Exception as e: print(f'on-screen text not read: {type(e).__name__}: {str(e)[:200]}', flush=True); read = []
            if read: res['text_blocks'] = read; res['text_local'] = screentext.VERSION
            else:
                for x in res.get('text_blocks') or []:
                    if isinstance(x, dict): x.pop('lines', None)
                res['text_withheld'] = True
            print(f'on-screen text read from the picture: {len(read)} blocks: ' + ' | '.join(' / '.join(b['lines']) for b in read), flush=True)
        res['duration'] = round(d, 3); res['cuts'] = cuts; res['cuts_v'] = media.CUTS_V; res['fps'] = round(media.video_fps(v), 3)
        res['text_changes'] = changes; res['text_v'] = media.TEXT_V
    else:
        parts = [f'{"Single image post" if ref["kind"] == "photo" else "Carousel"} with {len(ref["slides"])} slides. Original caption: {ref.get("caption", "")[:600]}']
        for i, s in enumerate(ref['slides'][:10], 1): parts += [f'Slide {i}:', ('image', s)]
        parts.append('Read ALL text exactly. Return {"summary": what it is and why it works, "structure": e.g. repetition/sequence/list/story, '
                     '"slides": [{"lines": [exact text, one entry per row on screen], "position": "center|upper|lower", "size": "small|medium|large", "image": "what the photo shows", '
                     '"y": vertical centre of the text as a fraction of the image height (0 top, 1 bottom), '
                     '"line_h": height of one text line as a fraction of the image height (baseline to baseline; for one line: top of capitals to bottom of descenders, times 1.3), '
                     '"line_hs": [the same height measured for EACH row in lines, one number per row: rows in a bigger font get a bigger number], '
                     '"grid": null or {"cols": n, "rows": n, "tiles": ["what each tile shows, row by row"]} if a photo collage}]}')
        res = ai.claude_json('You reverse-engineer Instagram carousels precisely so they can be remade slide for slide.', parts, max_tokens=3000, temperature=0.1)
    res['v'] = text_layout.VERSION if ref['kind'] == 'reel' else 3   # 2: text blocks carry measured y and line_h; 3: and line_hs, the size of every row (words in different sizes)
    ref['analysis'] = res
    return ref

# ---------- concepts & plans ----------
def concept(brand, text):
    return ai.claude_json('You are Raoul\'s content strategist. Turn his voice braindump into one sharp post concept.\n\n' + writer(brand, text, new=True) + '\n\n' + story.SCREEN, [
        f'BRAINDUMP:\n{text}',
        'Return {"title": short working title, "format": "reel|carousel", "role": "SHOW|TEACH|TELL", "hook": on-screen hook, '
        '"idea": 2-3 sentences, "texts": [on-screen lines in order, with one *lime* span each], "shots": [what footage to use or shoot], '
        '"caption": full caption, "hashtags": ["#.."], "missing": what he still needs to shoot or tell, or ""}', strategy.label_instruction(brand)], temperature=0.7)

TEXT_UNREADABLE = 'The on-screen text of this example could not be read'

def without_words(a):
    """An analysis whose words the AI must not repeat: every text block with its number of rows and words instead."""
    out = []
    for b in a.get('text_blocks') or []:
        lines = b.get('lines') or []
        out.append({k: v for k, v in b.items() if k != 'lines'} | {'rows': len(lines), 'words': sum(len(str(l).split()) for l in lines)})
    return dict(a, text_blocks=out)

def _ref_text(ref):
    if not ref: return 'No example post. Choose structure yourself following the brand formats.'
    a = ref.get('analysis', {})
    if a.get('text_local'): a = without_words(a)
    return f'EXAMPLE POST ({ref["kind"]}, {ref.get("url", "")}):\n' + json.dumps(a, ensure_ascii=False)[:16000]

def plan(brand, kind, request, ref=None, exact=False, post=False, sound=None, caption_style=None, narration_duration=None, footage_ids=None, reel_options=None, chrono=False):
    lib = catalog(footage_ids)
    if kind == 'reel':   # Raoul 2026-12-13: a reel only ever shows video, never a photo
        lib = [c for c in lib if c.get('type') != 'photo']
        if not lib: raise ai.AIError('Er staan geen video\'s in je library. Een reel bestaat alleen uit video: upload eerst wat video\'s bij Library.')
    if not lib: raise ai.AIError('Je library is leeg. Upload eerst wat video\'s en foto\'s bij Library.')
    if kind == 'reel' and not chrono:
        lib.sort(key=lambda c: freshness_key(c) + (c['id'],))
    lib_txt = json.dumps(lib, ensure_ascii=False)
    an = (ref or {}).get('analysis') or {}
    own_text = ''
    if exact and an.get('text_local'):
        own_text = ('THE APP ITSELF FILLS IN THE EXAMPLE\'S OWN WORDS afterwards. In "lines" write only the placeholder "…" for every row (as many as "rows"), one block per text_block at the same times. '
                    'Do not guess or quote the words. ONLY if the request asks for other on-screen text: write that text instead of placeholders. ')
    elif exact and an.get('text_withheld'):
        if not (request or '').strip(): raise ai.AIError(TEXT_UNREADABLE)   # never other words than the example's unless he asks
        own_text = 'The example\'s words are not available: use the on-screen text the request gives, in the form of the example (blocks, rows, case). If the request gives no such text, write only "…" in every row. '
    mode = ('EXACT REMAKE: copy the example exactly in form: same number of blocks/slides, same timing, same layout (a photo collage stays a collage '
            'with the same number of tiles, columns and rows), same text position, size, line breaks and case. '
            + own_text +
            ('' if own_text else 'KEEP THE EXAMPLE\'S ON-SCREEN TEXT WORD FOR WORD (same language) and the same rows: every entry in "lines" is one row of the original, so rows in a different size stay their own row. ')
            +
            'Mark the most important word (or two) of every block/slide with one *lime* span (his accent colour; if the original colours a word, that word), max one span per block. '
            'unless the request asks for other text: then write that text in Raoul\'s voice, same length and line breaks. '
            'Only the footage changes: pick the library clip that best matches each original shot or photo: same kind of moment, '
            'same setting (indoor/outdoor) and same light (a bright sunny clip never stands in for a dark night shot if anything darker fits).') if exact else \
           ('Use the example (if any) as inspiration for format and pacing, then follow the request.\n' + story.SCREEN + '\n' + HOUSE + '\n' + cinematic_selection())
    if kind == 'reel' and (text_layout.scatter_reference(ref) or text_layout.requested(request)):
        mode += '\nSPATIAL TEXT OVERRIDE: the example uses independent words/short labels scattered across the image. Keep the labels simultaneously visible, one entry per label in lines, in reference order, with the same number of entries per temporal state when replacing words. Use varied independent x and y positions across the whole frame, never two fixed columns or a grid of rows. Reserve a clear area for the main headline and subtitle, with no text collisions. Do not turn the labels into a sentence or a sequential centred caption. This overrides the house text rules.'
    sysp = 'You turn requests into exact edit plans for Raoul\'s Instagram, using only his own footage.\n\n' + task(request, new=not exact and 'LOCKED ON-SCREEN TEXT' not in (request or ''))
    if kind == 'reel':
        a = (ref or {}).get('analysis', {})
        dur = a.get('duration')
        cuts = a.get('cuts') or []
        if narration_duration: timing = f'Duration MUST be {narration_duration:.3f}s to cover the existing voice-over. Plan contiguous moving b-roll throughout; use 1–3 second shots. Text timing will be generated from the spoken words.'
        elif exact and dur: timing = f'Duration MUST be {dur}s. Use these measured cut times as shot boundaries: {cuts}.'
        elif dur and len(cuts) >= 3 and (ref or {}).get('kind') == 'reel':   # his own story on the example's sound: cut where its editor cut
            timing = (f'The reel uses the example\'s sound, so it must be cut on that sound. Duration: at most {dur}s (8-16s). '
                      f'The example\'s measured cuts, which sit exactly on the beats of its sound: {cuts}. Every shot boundary and every text '
                      'change MUST be one of these times, never a time in between. Follow the example\'s pacing: where it cuts fast, cut on '
                      'each of those cuts; where it holds, hold. You may skip a cut to keep a shot longer.')
        elif sound and sound.get('dur'):   # no example, but a trending sound he picked: cut on that music
            sd = sound['dur']; hits = [h for h in sound.get('hits') or [] if h <= min(sd, 16)]
            timing = (f'The reel is cut on the music "{sound.get("song") or "trending sound"}"' + (f' by {sound["artist"]}' if sound.get('artist') else '') +
                      f' ({sound.get("bpm") or "?"} BPM, one beat every {sound.get("spb") or "?"}s). Duration: 8-16s and at most {round(sd, 2)}s (the length of the sound). '
                      f'Clear hits in the music (s): {hits[:60]}. Beats (s): {[b for b in sound.get("beats") or [] if b <= 16][:64]}. '
                      'Every shot boundary and every text change MUST be one of these times (a hit where there is one, else a beat). '
                      'Cut fast where the hits come quickly, hold a shot where the music is calm. Text blocks stay at least 2 beats.')
        else: timing = 'Duration 8-16s. Cut on a 120 BPM grid: shot boundaries on multiples of 0.5s, mostly 1.0-2.0s shots, text blocks change on multiples of 2.0s.'
        ask = ('Return {"title", "kind": "reel", "dur": seconds, '
               '"shots": [{"t0", "t1", "clip_id": id from LIBRARY, "start": second inside that clip (inside a good segment), "speed": optional whole-number speed-up 2 or 3, or a ramp like [3, 1] for movement (whole numbers only and never below 1: 1.5x or 0.85x plays as a stutter)}], '
               '"blocks": [{"t0", "t1", "lines": ["text with one *lime* span"]}], "text_size": "small|medium|large", '
               '"caption", "hashtags": ["#.."], "sound": "type of sound to pick in Instagram (or keep original audio)", "notes": what you changed vs the example}. '
               'Shots must be contiguous from 0 to dur. Every shot shows something moving (him, hands, light, traffic): in a fast edit a still photo or a frame where nothing moves looks like the video froze. Only video clips, never a photo. A clip marked calm hardly moves: use it only for a shot under 1 second. The first shot hooks (the hook moves and is clearly visible: avoid near-black or unreadable clips as the opening shot; purposeful low-key light is fine if the subject is visible). '
               'VARIETY IS A PRIORITY: choose a different set of clips from his last five reels. Avoid any clip with recent_reels > 0 whenever a relevant usable alternative exists. Prefer total_uses=0, then the least-used clips. Never choose an opening shot with recent_openings > 0 if another relevant readable moving shot exists. If reusing a clip is necessary, choose a different good moment from recent_starts. Match the story, light and people; never use unrelated footage just for variety. '
               'Do not reuse the same clip moment twice. Keep each block on screen long enough to read (min 1.5s).')
    else:
        ask = ('Return {"title", "kind": "carousel", "slides": [{"clip_id": id from LIBRARY, "t": second in clip, "lines": ["text"], "y": 0.1-0.9 or null} '
               'or {"grid": [{"clip_id", "t"} one per tile, row by row], "cols": 1-4, "rows": 1-4, "lines": [..], "y"} for a photo collage], '
               '"text_size": "small|medium|large", "caption", "hashtags": ["#.."], "notes"}. '
               'Use a different clip moment for every tile. Prefer clips with a low "used" count when a fresh clip fits just as well. Moody frames work best, but the subject must stay clearly visible: '
               'never a near-black unreadable frame; purposeful low-key light is fine if the subject is visible, and pick t inside a good segment. Max 20 slides. If the request contains an ordered original slide outline, preserve its number and order unless the user specifically asks to shorten it.' +
               (' This is a single-image POST like the example: return exactly ONE slide.' if post else ''))
        timing = ''
    if kind == 'reel' and caption_style in ('cinematic-bold', 'cinematic-film'):
        mode += ('\nSPECIAL FORMAT overrides the small lime house typography: cinematic montage from his own video library, no talking head. ' + ('The request is an exact spoken script. Match the footage to its meaning; captions are supplied separately. ' if narration_duration else 'No voiceover. ') +
                 'Make a coherent sequence of natural 2-6 word phrases, each readable on its own. '
                 'When Raoul provides exact on-screen text, retain all of that wording in order, splitting at natural phrase boundaries. Do not invent dialogue. '
                 + ('Use a full-height frame, short conversational lowercase phrases, changing every 0.6-1.6 seconds (override the normal 2-second text grid). Let phrases start on shot cuts when practical. On roughly one in three phrases mark ONLY the final strong word with *asterisks* (e.g. having a lot of *passion*, wanted that *FREEDOM*). It appears on an oversized second row with contrast ink. Other phrases have NO marks. Avoid generic lime highlights.' if caption_style == 'cinematic-bold' else 'Use pure white captions without asterisks and a centered 4:3 film frame, favour wider compositions that can be cropped to 4:3, and small serif captions.'))
    if kind == 'reel' and not exact:
        mode += '\n' + reel_style.direction(reel_options)
    if chrono:
        many = len(footage_ids) > footage.USE_ALL
        mode += ('\nHIS OWN FOOTAGE, IN THE ORDER IT WAS FILMED: the library below is exactly the footage this reel is about, first filmed first. Never choose an unlisted ID. This overrides freshness and variety, and '
                 'the opening is simply the first clip. '
                 + ('There is more than fits: pick 8 to 12 videos that together show the whole day from beginning to end, skip look-alikes, each used once. ' if many else 'Use EVERY listed video at least once. ')
                 + 'The shots follow the order of the list and never go back to an earlier video. Let the text follow the same line, so the words fit what is on screen at that moment. The duration may go up to 16s when the videos need it.')
    elif footage_ids:
        mode += '\nMANUAL FOOTAGE OVERRIDE: the library below is the exact set the user selected. Use EVERY listed video at least once. Never choose an unlisted ID. Manual selection overrides freshness, variety and other preferences. Arrange them meaningfully; use extra shots only if necessary.'
    return ai.claude_json(sysp, [f'MODE: {mode}', f'REQUEST (Raoul, may be Dutch):\n{request or "-"}', _ref_text(ref), timing,
                                 f'LIBRARY (his footage):\n{lib_txt}', ask, strategy.label_instruction(brand)], max_tokens=8000, temperature=0.5, shared=shared(brand), ttl=SHARED_TTL)

def revise(brand, item, feedback, media_ids=None):
    selected_ids = (item.get('request') or {}).get('footage_ids') if not item.get('edited') else None
    lib = catalog(None if media_ids else selected_ids)
    # Deduplication must not hide an explicitly attached asset.
    for cid in media_ids or []:
        c = db.get('library', cid)
        if c and c.get('status') == 'ready' and not any(r['id'] == cid for r in lib):
            lib.append({'id':cid, 'type':c.get('kind'), 'dur':c.get('dur',0), 'desc':c.get('desc',''), 'note':c.get('note',''), 'tags':c.get('tags',[])})
    lib_txt = json.dumps([c for c in lib if item.get('kind') != 'reel' or c.get('type') != 'photo'], ensure_ascii=False)
    if media_ids: feedback += '\nExplicitly attached media IDs (prioritize when requested, retain existing footage where not changed): ' + ', '.join(media_ids)
    sysp = 'You revise an existing edit plan for Raoul\'s Instagram based on his feedback. Change only what the feedback asks.\n\n' + task(feedback)
    if (item.get('plan') or {}).get('template') == 'btb':   # keep the magazine: layouts, photo counts, cover first and outro last
        sysp += '\n\n' + BTB
    if (item.get('plan') or {}).get('template') == 'textpost':
        sysp += ('\n\nThis is a TEXT POST: one slide, his own words (lines = paragraphs) in a Threads-style card on one photo, with his profile picture '
                 'and handle. Keep exactly one slide; change the words only where the feedback asks, otherwise leave them word for word.')
    if (item.get('plan') or {}).get('template') == 'chat':
        sysp += ('\n\nThis is a CHAT reel: "texts" are the messages in order, "bub" says who sends one: "l" the other person, "r" Raoul. Change messages in '
                 '"lines", add or remove whole entries only when the feedback asks. Lowercase, at most 7 words, no full stop, no emoji. The app sets times and places.')
    return ai.claude_json(sysp, [f'CURRENT PLAN:\n{json.dumps(item["plan"], ensure_ascii=False)}',
                                 f'CURRENT CAPTION:\n{item.get("caption", "")}\nHASHTAGS: {item.get("hashtags", [])}',
                                 f'FEEDBACK (may be Dutch):\n{feedback}', f'LIBRARY:\n{lib_txt}',
                                 'Return the full updated plan in the same JSON schema, including "caption" and "hashtags". '
                                 'For scattered/criss-cross text feedback, keep all existing words and timings, one label per lines entry. Do not rewrite or shorten them merely to change layout. '
                                 'He placed texts himself: keep "x", "y", "layers" and "texts" (extra texts) as they are unless the feedback asks; to remove all extra texts return "layers": [] and "texts": [].'], max_tokens=8000, temperature=0.4, shared=shared(brand), ttl=SHARED_TTL)

# ---------- template: Behind The Build (weekly magazine carousel) ----------
BTB = """FORMAT: "BEHIND THE BUILD", Raoul's weekly recap carousel, laid out like a magazine issue (one issue per week).
Slide 1 is the COVER, the last slide the OUTRO, every slide in between is one CHAPTER of his week (6 to 8 chapters, 8-10 slides in total).
- COVER: {"layout": "cover", "grid": [1 photo: the strongest portrait-like frame of the week, him in it if possible], "lines": ["where and when, e.g. Amsterdam, 7-13 dec."]}.
  The big title, week number and the table of contents are added by the template.
- CHAPTER: {"layout": one of the layouts below, "topic": ONE word for the contents list (Work, Build, Life, Family, Training, Shoot...),
  "grid": [photos the layout needs], "lines": ["ONE sentence, 6-14 words, what happened, with the key words marked *like this* (they print bold)"],
  "title": 2-4 words (only for sidebar and headline), "meta": "date | place" (only for offset, optional)}.
  Layouts (number of photos):
    split (2): two photos side by side, text on a dark band below.
    trio (3): one wide photo with the text on it, two photos below.
    block (1): full photo, a lime colour block with the text top left.
    offset (2): two photos offset on paper, text under the first one.
    sidebar (1): photo with a paper strip on the left that carries the big title, read upwards.
    inset (2): one tall photo with the text on it and a small second photo next to it.
    headline (1): photo next to a lime panel, a big title on paper below it.
    frame (1): photo in a dark frame, text below.
  Never use the same layout twice in a row; use at least 5 different ones. The photo count must match the layout.
- OUTRO: {"layout": "outro", "grid": [1 photo: a calm wide frame, e.g. his desk or a room at the end of the day], "lines": ["Thanks for following along."]}
  ("see you in week N" is added by the template).
Chapters follow the week in order, mixing work on his business with life (family, training, walks), like a diary. Only facts from the request
and FACTS; if he names fewer moments than chapters, make fewer chapters rather than inventing. Prefer footage from THIS week (low "days_ago").
On-screen text here may be longer than the usual 7 words (a magazine caption), still plain and in his voice, max one marked span per sentence."""

def plan_btb(brand, request, week, year):
    """A 'Behind The Build' issue: cover, chapters in magazine layouts, outro. Clips carry days_ago so this week's footage comes first."""
    import time as _t
    lib = catalog(); now = _t.time(); created = {c['id']: c.get('created') for c in db.all('library')}
    for c in lib:
        if created.get(c['id']): c['days_ago'] = round((now - created[c['id']]) / 86400, 1)
    if not lib: raise ai.AIError('Je library is leeg. Upload eerst de foto\'s en video\'s van deze week bij Library.')
    sysp = 'You turn Raoul\'s week into his weekly "Behind The Build" carousel, using only his own footage.\n\n' + writer(brand, request)
    ask = ('Return {"title": "Behind the build: week ' + str(week) + '", "kind": "carousel", "template": "btb", '
           '"slides": [{"layout", "topic"?, "title"?, "meta"?, "grid": [{"clip_id": id from LIBRARY, "t": second in clip}], "lines": ["..."]}], '
           '"caption", "hashtags": ["#.."], "notes"}. '
           'Use a different clip moment for every photo, and every clip at most once in the whole issue. The subject must stay clearly visible: '
           'never a near-black unreadable frame, pick t inside a good segment. Caption: line 1 "Behind the build, week ' + str(week) + '." '
           'then a short recap of the week in his voice.')
    return ai.claude_json(sysp, [BTB, cinematic_selection(), f'THIS ISSUE: week {week} of {year}.', f'REQUEST (Raoul, what happened this week, may be Dutch):\n{request or "-"}',
                                 f'LIBRARY (his footage):\n{json.dumps(lib, ensure_ascii=False)}', ask, strategy.label_instruction(brand)], max_tokens=8000, temperature=0.5)

def caption_textpost(brand, text):
    """Caption + max 3 hashtags for a Tekstpost: the words on the image are his and stay as they are."""
    sysp = 'You write the Instagram caption for a text post by Raoul (his own words on one of his photos).\n\n' + writer(brand, text)
    return ai.claude_json(sysp, [f'TEXT ON THE IMAGE (his, do not change it):\n{text}',
                                 'Write a short caption that adds to the text (context, a story line or a question), not a repeat of it, in the '
                                 'BRAND LANGUAGE. Return {"caption": "...", "hashtags": ["#..", max 3]}', strategy.label_instruction(brand)], max_tokens=1500)

