"""How a post is built up as a story: shared by captions, on-screen text, concepts and spoken scripts.
Based on github.com/artemnovitckii/content-skills (MIT). The originals are in writing/content-skills, word for word: skill() puts one in a
prompt for the caption and for spoken scripts. ARC is the short version, for prompts that also plan footage and timing. Where the skills and
Raoul's own rules differ, HOUSE decides."""
import functools, os

_DIR = os.path.join(os.path.dirname(__file__), 'writing', 'content-skills')

@functools.lru_cache(None)
def skill(name):
    """The original skill text, without its front matter."""
    with open(os.path.join(_DIR, name + '.md'), encoding='utf-8') as f: t = f.read()
    return f'WRITING SKILL "{name}":\n' + t.split('---', 2)[2].strip()

HOUSE = """HOW TO USE THE WRITING SKILLS HERE. They are craft, his own words come first. Where they clash, this decides:
- The last line hands back to the first and may be worth repeating because of WHAT it says: concrete, his. Never a slogan, a moral or a neat contrast.
- A "but" and an open loop only where something really was in the way. He gave no conflict? Then "therefore" carries it. Never invent one.
- Short sentences come from how he talks, not from the rhythm rule. No fragments for effect.
- Skip their output formats, audit reports, platform tables and references to other skills or files. Answer only in the JSON asked for."""

ARC = """HOW TO BUILD THE STORY (decide this before you write a word):
1. ANGLE: of all the true things he said, the one that is most his. Name the angle everybody would take and push past it: is the
   real obstacle his own assumption; is the thing he was embarrassed by the asset; what did it quietly cause later; what does the "win" cost? One post, one angle.
2. FIRST AND LAST: fix where it starts and where it ends up. They belong together: the end is what follows from the start (what he does now, what it is
   for, what it cost), and it makes the first line mean more. The last line is plain information, not a quote for on a wall.
3. THE MIDDLE: the fewest beats that get from start to end. Between two beats must fit "but" (something is against it) or "so" / "because" (one leads
   to the other). If only "and then" fits, the beat is loose: cut it or find the link. The word itself does not have to be in the text.
4. The "but" has to be real: a doubt, a cost, an earlier try, someone's reaction, something he gives up. If he gave none, build on "so" and "because".
   Never invent an obstacle, and never blow up a small one.
A list, a comparison or a repeated pattern he asked for stays what it is."""

SCREEN = ARC + """
ON SCREEN the text blocks or slides together are that story, one beat each, in order. Read only the on-screen text from first to last: a stranger must be
able to follow it without the caption. No block that could be left out, no two blocks that say the same, and the last one lands the story instead of
summing it up. A deliberate series (same sentence, one word changed) needs a last slide that breaks or answers the pattern."""

SPOKEN = """
HE SPEAKS THIS SCRIPT: he says this out loud to one friend, about 2 words per second. Sentences of clearly different length. Read it aloud: whatever sounds like a
speech or an advert goes back to how he would say it."""

def loose(beats):
    """True when the beats are only strung together with 'and then'."""
    links = [str(b.get('link') or '').lower() for b in beats if isinstance(b, dict)][1:] if isinstance(beats, list) else []
    return len(links) >= 2 and not any(l in ('but', 'so', 'because') for l in links)
