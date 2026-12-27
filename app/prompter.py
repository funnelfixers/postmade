"""Teleprompter: Cue writes what he will say, he records himself in the app with the words on screen (static/prompter.js), and the
take goes into the talking-head edit (talkinghead.py) like any video of him.

A browser recording is not a normal video file: frames come at uneven moments, picture and sound may start at different times, and
some files have no length. tidy() makes it one, so the edit can cut picture and voice at the same moment."""
import os, subprocess
from . import ai, config, copycheck, example, planner, story, voice

NAME = 'postmade-take-'   # file name prefix prompter.js gives a recording
MAX = 1500                # characters, about 90 seconds of talking

SCRIPT = """You write the spoken script for a talking-head reel: Raoul reads it from a teleprompter while he looks into the camera.
- Only what he said, FACTS and relevant approved dated notes. Never invent an event, number, quote, person or result.
- 60 to 120 words, unless he asks for another length. At most 1400 characters.
- hooks: three different first sentences to choose from, best first, each at most 16 words and each from a DIFFERENT hook formula that fits this
  story. Each is the most concrete true thing he has, said straight away. No greeting, no "in this video". Written to be said, not read: no
  *lime* spans, no headline style. Every number and fact in it must come from him.
- rest: the script after that first sentence. It has to follow naturally from each of the three, so do not repeat the hook in it.
- Written for the ear: words he uses himself, short enough to say in one breath, one thought per sentence. No lists, no emoji, no
  headings, no stage directions, no asterisks. Write numbers the way he says them.
- An empty line where he takes a breath, every one to three sentences.
- When he also asks to show something in the video (a page, a screenshot), that is for the edit: never say it aloud.
- With an EXAMPLE STRUCTURE: follow its opening, its parts in their order, its pace and its length, filled only with what is his. Leave out a part he
  has nothing true for and ask for that in question; never fill it with something general. The structure never outranks his own words.
- No "comment X" or "follow me" at the end, unless he asks for it.
- When he gives a CURRENT SCRIPT and a CHANGE, change only what he asks and keep the rest word for word.
  The first of hooks is then the first sentence of the current script, unless the change is about the opening.
- question: when one concrete detail from him would make this clearly stronger, ask for it in one short English sentence. Otherwise ""."""

def script(brand, idea, current='', change='', form=None):
    """{'script', 'hooks', 'question'} from his idea, or his script with one change. The script opens with the first of hooks; the others can
    take its place. form: the structure of an example reel (example.ready)."""
    parts = [f'HIS IDEA (spoken or typed, may be Dutch):\n{idea}' if idea else None,
             f'CURRENT SCRIPT:\n{current}' if current else None, f'CHANGE: {change}' if change else None, example.for_script(form) if form else None,
             'Return {"hooks": [three first sentences], "rest": the text he reads aloud after the first sentence, "question": one short question or ""}']
    parts = [p for p in parts if p]
    system = '\n\n'.join([SCRIPT, planner.writer(brand, idea or current, new=not current), story.HOUSE, story.skill('storytelling'), copycheck.hooks_text(), story.SPOKEN])
    r = ai.claude_json(system, parts, max_tokens=2000, model=config.WRITER_MODEL)
    rest = str(r.get('rest') or '').replace('*', '').strip()
    if not rest: raise ai.AIError('Cue did not write a script. Try again.')
    hooks = _hooks(r.get('hooks'), '\n'.join([idea, current, change, planner.brand_text(brand)]), voice.own_words(brand, idea + '\n' + current))
    text = rest; room = MAX - max([len(h) for h in hooks] or [0]) - 2
    if len(text) > room:   # never half a sentence on the prompter
        cut = text[:room]; end = max(cut.rfind(x) for x in ('. ', '.\n', '? ', '?\n', '! ', '!\n'))
        text = cut[:end + 1] if end > 0 else cut
    return {'script': f'{hooks[0]}\n\n{text}' if hooks else text, 'hooks': hooks, 'question': str(r.get('question') or '').strip()[:300]}

def _hooks(raw, source, own):
    """The usable first sentences, in the writer's order: no number he never gave, no stock phrase, nothing too long to say in one breath."""
    out = []; first = None
    for h in raw if isinstance(raw, list) else []:
        h = ' '.join(copycheck.clean(str(h)).replace('*', '').split()) if isinstance(h, str) else ''
        if not h or h in out: continue
        first = first or h
        why = copycheck.hook_problem(h, source, own, 20)
        if why: print(f'spoken hook skipped ({why}): {h[:120]}', flush=True)
        else: out.append(h)
    return out[:3] or ([first] if first else [])   # the rest leans on an opening, so a doubtful one beats none; he reads it before he records

def is_take(name):
    return str(name or '').startswith(NAME)

def tidy(src):
    """The recording as a plain 30 fps mp4 with picture and sound both starting at 0. Returns the new path (src is removed), or src itself
    when it cannot be converted: the normal upload route then still gets a chance."""
    out = os.path.splitext(src)[0] + '.tidy.mp4'
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-map', '0:v:0', '-map', '0:a:0?', '-vf', 'fps=30:start_time=0,format=yuv420p',
                        '-af', 'aresample=48000:async=1:first_pts=0', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '15', '-c:a', 'aac', '-b:a', '192k',
                        '-movflags', '+faststart', out], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out) or not os.path.getsize(out):
        print('take: could not tidy the recording:', r.stderr[-300:], flush=True)
        if os.path.exists(out): os.remove(out)
        return src
    os.remove(src)
    return out
