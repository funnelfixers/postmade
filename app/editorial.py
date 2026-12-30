"""Editorial growth framework. Source: https://www.instagram.com/p/DhQeZwED4uM/ .
Use cached performance evidence to choose ideas; never treat it as proof of causation.
"""
import math
from collections import Counter

GUIDE = """CONTENT GROWTH STRATEGY (for original ideas and posts; use the creator's current brand, audience, pillars and voice):
- IDEA: start with a real moment or useful insight. When evidence exists, study outliers relative to each creator's own baseline and his own winners; repackage the underlying idea with fresh proof, a different angle or a new format, never repost the same message. Consider relevant older winners, under-explained ideas and a transferable format from a neighboring niche. Use actual research provided; if YouTube or other platform data is absent, do not claim to have searched it or that a topic is viral there.
- RETENTION: build beyond the hook. Every beat/slide offers new information, meaningful visual progress, a decision, or a development toward the promised payoff. Reveal in stages, show the next real step, and use a genuine mid-story turn only when supported. Remove filler or duplicate beats during planning; keep a quiet moment when it adds meaning. Preserve user-selected footage/order, exact copies, spoken words and requested timing; never manufacture a twist or impose rapid cuts.
- FOLLOW: give this audience a clear reason to return: a recognizable recurring series, a specific problem or aspiration the creator helps with, distinctive insight, or an honest next chapter. Choose one suitable reason, not a generic follow plea. Use the existing style and series; never tack on an artificial teaser or promise a future episode that is not planned.
- DIFFERENTIATION: put his experience and perspective before a generic topic. Find a fresh presentation, a useful analogy from elsewhere, an overlooked detail or an honest counterexample to conventional advice, without contrarian bait. For useful but dry topics, show the real example in action. Develop a personal framework only if his evidence actually supports it.
- TRUST: show real process or proof instead of unsupported claims; explain why the result or decision makes sense, including the limits and what failed if known. A product demo needs footage of the actual action/result, not generic laptop B-roll. Use specific real examples; if evidence is missing, ask for it or make the potential idea explicitly a question/experiment instead of inventing it.
For open suggestions choose a primary purpose (reach, retention, follow, distinction, or trust) and say in the existing why/brief what makes it useful now. Quiet lifestyle posts may build recognition and connection rather than teach or sell. Apply the Hook Engine at the start; this framework governs the whole idea and story. Explicit user direction and fixed text always win."""

def _number(value):
    return type(value) in (int, float) and math.isfinite(value)

def own_winners(posts, limit=3):
    """Only mature measured posts with at least four comparable posts and >=2x own median."""
    comparable = {}
    for p in posts:
        if (isinstance(p, dict) and isinstance(p.get('code'), str) and p['code']
                and p.get('metric') in ('views', 'likes') and _number(p.get('x')) and _number(p.get(p['metric']))):
            comparable.setdefault(p['code'], p)
    valid = list(comparable.values())
    counts = Counter(p['metric'] for p in valid)
    seen = set()
    rows = []
    for p in sorted(valid, key=lambda x: -x['x']):
        code = p.get('code')
        if not isinstance(code, str) or not code or code in seen or counts[p['metric']] < 4 or p['x'] < 2:
            continue
        seen.add(code)
        rows.append({'code': code, 'kind': p.get('kind'), 'date': str(p.get('ts') or '')[:10],
                     'metric': p['metric'], 'value': p[p['metric']], 'times_own_median': p['x'],
                     'caption_excerpt': str(p.get('caption') or '')[:240]})
        if len(rows) >= limit:
            break
    return rows

def evergreen_candidates(posts, limit=3):
    """Older measured Discover winners, diverse creators; inspiration, not current trend/audio."""
    eligible = [p for p in posts if isinstance(p, dict) and p.get('kind') == 'reel' and not p.get('pinned')
                and _number(p.get('age_h')) and 30*24 < p['age_h'] <= 60*24
                and _number(p.get('x')) and p['x'] >= 2
                and _number(p.get('normal_n')) and p['normal_n'] >= 4
                and _number(p.get('views')) and p['views'] >= 2000
                and (p.get('followed') or (_number(p.get('fit')) and p['fit'] >= 6))
                and p.get('code') and p.get('owner')]
    rows, seen = [], set()
    for p in sorted(eligible, key=lambda x: (-x['x'], x['age_h'])):
        owner = str(p['owner']).casefold()
        if owner in seen: continue
        seen.add(owner)
        rows.append(p)
        if len(rows) >= limit: break
    return rows
