/* Finding the right clip in the picker: which clips look most like the one being replaced, and searching in what the clips show.
   Works on the description and tags every clip already has, in the browser, so it is instant and costs nothing. */
const PK_STOP = new Set(('a an the and or of in on at to for with from into onto over by as is are was be it its he his him she her they their you your i my we our this that these those '
  + 'while who what when not no but so just very one some there here out up down off '
  + 'video clip footage shot scene camera person man woman raoul een de het en van met zijn voor naar op te dat die je ik').split(' '));
const pkRaw = t => String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
function pkStem(w) {   // walks, walking and walked are the same word
  if (w.length > 5) w = w.replace(/ing$/, ''); if (w.length > 4) w = w.replace(/ed$/, '');
  if (w.length > 3) w = w.replace(/([^s])s$/, '$1').replace(/e$/, '');
  return w.length > 3 ? w.replace(/([^aeiou])\1$/, '$1') : w;
}
const pkWords = t => [...new Set(pkRaw(t).filter(w => w.length > 2 && !PK_STOP.has(w)).map(pkStem))];
const pkShows = c => [c.desc, ...(c.tags || [])].join(' ');
/* rare words say more than words that half the library has */
function pkWeights(docs) {
  const n = {}; docs.forEach(d => d.forEach(w => { n[w] = (n[w] || 0) + 1; }));
  return w => Math.log(1 + docs.length / (n[w] || 1)) ** 2;
}
function pkAlike(want, has, weight) {
  const sum = ws => ws.reduce((a, w) => a + weight(w), 0), all = Math.sqrt(sum(want) * sum(has));
  return all ? sum(want.filter(w => has.includes(w))) / all : 0;
}
/* The clips that fit best in place of `now`, best first.
   o.text: the words on screen at that moment; o.used: ids already in this post; o.need: seconds of video the spot takes; o.video: no photos */
function pickBest(clips, now, o = {}) {
  const docs = clips.map(c => pkWords(pkShows(c))), weight = pkWeights(docs);
  const look = now ? pkWords(pkShows(now)) : [], said = pkWords(o.text);
  return clips.map((c, i) => {
    if (c.id === now?.id || o.used?.has(c.id) || !docs[i].length) return null;
    if (c.kind === 'photo' ? o.video : (c.dur || 0) < (o.need || 0)) return null;
    let s = pkAlike(look, docs[i], weight) + 0.8 * pkAlike(said, docs[i], weight);
    if (s < 0.1) return null;   // nothing in common: rather no suggestion than a random one
    if (now) s += ['people', 'light', 'framing'].reduce((a, k) => a + (now[k] && now[k] === c[k] ? 0.05 : 0), 0);
    return {c, s};
  }).filter(Boolean).sort((a, b) => b.s - a.s).slice(0, o.max || 6).map(x => x.c);
}
/* The clips that show what he typed, best first. meaning: per thing he asked for, the words the library may use for it
   ("buiten lopen" -> [["outdoor", "street"], ["walking"]]), or null while only his own words are known.
   Returns {clips, close}; close = no clip has everything he asked for, these come nearest. */
function pickSearch(clips, q, meaning) {
  const typed = pkRaw(q); if (!typed.length) return {clips, close: false};
  const rows = clips.map(c => {
    const raw = pkRaw([pkShows(c), c.note, c.people, c.light, c.framing, c.camera].join(' ')), stems = new Set(raw.map(pkStem));
    const own = typed.filter(w => stems.has(pkStem(w)) || w.length > 2 && raw.some(r => r.startsWith(w))).length;
    const met = (meaning || []).filter(alts => alts.some(a => { const ws = pkRaw(a).map(pkStem); return ws.length && ws.every(w => stems.has(w)); })).length;
    const full = own === typed.length || !!meaning?.length && met === meaning.length;
    return {c, full, s: Math.max(own / typed.length, meaning?.length ? met / meaning.length : 0) + (own === typed.length ? 0.5 : 0)};
  });
  const full = rows.filter(r => r.full), hits = full.length ? full : rows.filter(r => r.s > 0);
  return {clips: hits.sort((a, b) => b.s - a.s || (b.c.created || 0) - (a.c.created || 0)).map(r => r.c), close: !full.length && hits.length > 0};
}
