/* Swipe back, like iOS: drag a screen to the right to go back, instead of only the arrow top left.
   The screen follows your finger and the screen underneath is already visible. Let go past a third of the width
   (or flick) and it slides away and the screen's own back button runs, so closing does exactly what the arrow does.
   Starts anywhere on the screen; over something that scrolls sideways (carousel slides, chips, a slider)
   only from the left edge, so those keep working. Same rule for the native iPhone app later. */
(() => {
  const $ = s => document.querySelector(s), shown = s => { const e = $(s); return e && !e.classList.contains('hidden'); };
  const EDGE = 28;
  /* the topmost screen that has a back arrow, and that arrow. Full-screen editors and the viewer have their own gestures. */
  function target() {
    if (shown('#edPick')) return {el: $('#edPick'), back: $('#edPickBack')};
    if (['#editor', '#carEd', '#viewer', '#reveal', '#edTextEd'].some(shown)) return null;
    if (shown('#poshSheet')) return {el: $('#poshSheet'), back: $('#poshSheet [data-close]')};
    for (const [s, b] of [['#sndSheet', '#sndBack'], ['#inSheet', '#inBack'], ['#sheet', '#sheetBack']])
      if (shown(s)) return {el: $(s), back: $(b)};
    if (shown('#tab-brand')) {
      const p = document.querySelector('#tab-brand .spage:not(.hidden)');
      if (p) return {el: p, back: p.querySelector('[data-back]'), page: true};
    }
    if (document.body.classList.contains('posh-on') && shown('#tab-make')) return {el: $('#tab-make'), back: $('#backPosh')};   // Options, opened from Cue
    return null;
  }
  /* things that use a sideways drag themselves */
  function sideways(node, stop) {
    for (let n = node; n && n !== stop && n.nodeType === 1; n = n.parentElement) {
      if (n.matches('input, textarea, select, video, [data-noswipe], .swipe')) return true;
      if (n.scrollWidth > n.clientWidth + 2) { const o = getComputedStyle(n).overflowX; if (o === 'auto' || o === 'scroll') return true; }
    }
    return false;
  }

  let g = null;   // the gesture in progress
  document.addEventListener('touchstart', e => {
    g = null;
    if (e.touches.length !== 1) return;
    const t = target(); if (!t || !t.back) return;
    const x = e.touches[0].clientX, y = e.touches[0].clientY;
    if (x > EDGE && sideways(e.target, t.el)) return;
    g = {t, x0: x, y0: y, dx: 0, on: false, last: [[x, performance.now()]]};
  }, {passive: true});

  document.addEventListener('touchmove', e => {
    if (!g) return;
    const x = e.touches[0].clientX, y = e.touches[0].clientY, dx = x - g.x0, dy = y - g.y0;
    if (!g.on) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      if (dx <= 0 || Math.abs(dx) < Math.abs(dy) * 1.3) { g = null; return; }   // a scroll or a left swipe: not ours
      start(g);
    }
    e.preventDefault();
    g.dx = Math.max(0, dx);
    g.last.push([x, performance.now()]); if (g.last.length > 5) g.last.shift();
    move(g, g.dx);
  }, {passive: false});

  const end = () => {
    if (!g || !g.on) { g = null; return; }
    const cur = g; g = null;
    const [a, b] = [cur.last[0], cur.last[cur.last.length - 1]], v = (b[0] - a[0]) / Math.max(1, b[1] - a[1]);   // px per ms
    const w = innerWidth;
    if (cur.dx > w * .33 || (v > .45 && cur.dx > 40)) finish(cur, w); else cancel(cur);
  };
  document.addEventListener('touchend', end, {passive: true});
  document.addEventListener('touchcancel', () => { if (g && g.on) cancel(g); g = null; }, {passive: true});

  function start(g) {
    g.on = true;
    const el = g.t.el;
    el.classList.add('sb-drag');
    el.style.transition = 'none';
    if (g.t.page) {   // Merk sub-screen: show the Merk list underneath while you drag
      const r = el.getBoundingClientRect(), root = $('#setRoot');
      root.style.cssText = `position:fixed;left:${r.left}px;width:${r.width}px;top:${r.top + scrollY}px;pointer-events:none`;   // where the Merk list sits when you go back
      root.classList.remove('hidden'); root.classList.add('sb-under');
      g.under = root;
    } else {
      g.under = null;
    }
    document.documentElement.classList.add('sb-on');
  }
  function move(g, dx) {
    const w = innerWidth, p = Math.min(1, dx / w);
    g.t.el.style.transform = `translate3d(${dx}px,0,0)`;
    if (g.under) { g.under.style.transform = `translate3d(${(p - 1) * w * .25}px,0,0)`; g.under.style.opacity = .5 + p * .5; }
    document.documentElement.style.setProperty('--sb-p', p.toFixed(3));
  }
  function settle(g, x, done) {
    const el = g.t.el, ms = 260;
    el.style.transition = `transform ${ms}ms cubic-bezier(.2,.8,.2,1)`;
    if (g.under) g.under.style.transition = `transform ${ms}ms cubic-bezier(.2,.8,.2,1), opacity ${ms}ms`;
    requestAnimationFrame(() => move(g, x));
    setTimeout(done, ms);
  }
  function cleanup(g) {
    const el = g.t.el;
    el.classList.remove('sb-drag'); el.style.transition = ''; el.style.transform = '';
    if (g.under) { g.under.classList.remove('sb-under'); g.under.style.cssText = ''; g.under.classList.add('hidden'); }   // cancelled: the sub-screen stays
    document.documentElement.classList.remove('sb-on'); document.documentElement.style.removeProperty('--sb-p');
  }
  function cancel(g) { settle(g, 0, () => cleanup(g)); }
  function finish(g, w) {
    if (window.haptic) haptic('light');
    settle(g, w, () => {
      /* the screen is already gone: run its back button without its own exit animation */
      document.documentElement.classList.add('sb-swiped');
      g.t.el.classList.add('hidden');   // the back button may close with a delay (saving, history): don't let it flash back
      if (g.under) { g.under.classList.remove('sb-under'); g.under.style.cssText = ''; }
      g.under = null; cleanup(g);
      try { g.t.back.click(); } finally { setTimeout(() => document.documentElement.classList.remove('sb-swiped'), 50); }
    });
  }
  window.swipedBack = () => document.documentElement.classList.contains('sb-swiped');
})();
