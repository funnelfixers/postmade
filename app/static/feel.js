/* Feel: haptics, press feedback and screen transitions for the whole app.
   Kept apart from app.js so the native iPhone app can copy the same rules:
   haptic('light'|'medium'|'success'|'error') maps 1-on-1 to UIImpactFeedbackGenerator / UINotificationFeedbackGenerator,
   and swap() to a matchedGeometryEffect between a thumbnail and the screen it opens. */
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)');
  /* iOS Safari has no navigator.vibrate, but since iOS 18 tapping the label of an <input switch> gives a real haptic tick.
     It only fires inside a user gesture; outside one (a render that finishes) it silently does nothing. */
  let sw = null;
  function tick() {
    if (!sw) {
      sw = document.createElement('label'); sw.setAttribute('aria-hidden', 'true');
      sw.style.cssText = 'position:fixed;left:-99px;top:0;width:1px;height:1px;opacity:0;pointer-events:none;overflow:hidden';
      const i = document.createElement('input'); i.type = 'checkbox'; i.setAttribute('switch', ''); i.tabIndex = -1;
      sw.append(i); document.body.append(sw);
    }
    sw.click();
  }
  const PAT = {light: [8], medium: [14], success: [10, 70, 16], error: [24, 60, 24, 60, 24]};
  window.haptic = (kind = 'light') => {
    if (localStorage.pmHaptics === '0') return;
    try {
      if (navigator.vibrate && !/iP(hone|ad|od)/.test(navigator.userAgent)) { navigator.vibrate(PAT[kind] || PAT.light); return; }
      tick();
      if (kind === 'success' || kind === 'error') setTimeout(tick, kind === 'success' ? 90 : 70);
    } catch (e) {}
  };
  /* one tick for every real choice: a tab, a chip, a segment, a primary button. Not for scrolling or typing. */
  const TICK = '.nav button, .seg button, .lseg button, .chips button, .tpl button, .btn.primary, .srow, .mic, .vtog';
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest(TICK);
    if (b && !b.disabled && !b.classList.contains('on')) haptic(b.matches('.btn.primary, .mic') ? 'medium' : 'light');
  }, true);

  /* swap(update, from, to): run a screen change as a View Transition. `from` is the element the eye follows (a tile),
     `to()` returns the element it becomes (the player). Without View Transitions the CSS slide-in does the work. */
  window.canVT = () => !!document.startViewTransition && !reduce.matches;
  window.swap = (update, from, to) => {
    if (!canVT()) { update(); return Promise.resolve(); }
    if (from) from.style.viewTransitionName = 'hero';
    document.documentElement.classList.add('vt');
    const t = document.startViewTransition(async () => {
      if (from) from.style.viewTransitionName = '';
      await update();
      const el = to && to(); if (el) el.style.viewTransitionName = 'hero';
    });
    return t.finished.catch(() => {}).finally(() => {
      document.documentElement.classList.remove('vt');
      const el = to && to(); if (el) el.style.viewTransitionName = '';
      if (from) from.style.viewTransitionName = '';
    });
  };
})();
