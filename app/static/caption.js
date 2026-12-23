/* Caption check: what Instagram shows before "... more", the hashtag count and the number of asks. Pure, so tests can run it in node.
   Ask patterns from instagram-agent-skill (MIT, see app/writing/LICENSE). The cut is about 125 characters; the exact spot differs per phone. */
const CAP_CUT = 125, CAP_TAGS = 5;
const CAP_ASKS = [/\bcomment (?:the word |["“])?[A-Z0-9]{2,}\b/, /\b(?:dm|message) me\b/i, /\bsave (?:this|it)\b/i, /\b(?:share|send) (?:this|it)\b/i,
  /\bfollow (?:me|for|along)\b/i, /\blink in (?:my )?bio\b/i, /\b(?:swipe|tap) (?:through|left|right|for|to)\b/i];
function captionCheck(caption, tags) {
  const text = (caption || '').trim(), chars = [...text], cut = chars.length > CAP_CUT;
  const visible = cut ? chars.slice(0, CAP_CUT).join('').trimEnd() : text;
  const first = [...text.split('\n')[0].trim()].length;
  const all = new Set([...(tags || []).map(t => String(t).trim()).filter(Boolean).map(t => t.startsWith('#') ? t : '#' + t), ...(text.match(/#[\p{L}\p{N}_]+/gu) || [])].map(t => t.toLowerCase()));
  const last = text.split('\n').filter(l => l.trim() && !/^\s*#/.test(l)).pop() || '';
  const questions = (last.match(/\?/g) || []).length;   // a question in line 1 is a hook; the ask sits at the end
  const asks = CAP_ASKS.filter(r => r.test(text)).length + questions;
  const checks = [];
  if (/^[#@]/.test(text)) checks.push({ok: false, text: 'Starts with a hashtag or mention. Open with a sentence.'});
  else checks.push(first <= CAP_CUT ? {ok: true, text: 'First line is fully visible'} : {ok: false, text: `First line is cut off after about ${CAP_CUT} characters`});
  checks.push(all.size <= CAP_TAGS ? {ok: true, text: `${all.size} of ${CAP_TAGS} hashtags`} : {ok: false, text: `${all.size} hashtags. Instagram allows ${CAP_TAGS}`});
  if (asks) checks.push(asks === 1 ? {ok: true, text: 'One clear ask'} : {ok: false, text: `${asks} asks. Keep one`});   // none is fine: a story may just end
  return {text, visible, cut, tags: all.size, asks, checks};
}
if (typeof module !== 'undefined') module.exports = {captionCheck};
