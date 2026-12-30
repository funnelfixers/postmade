/* React to an earlier message in the chat with Cue: pull it to the left and let go. One card of an answer (a script, a proposal) can be
   pulled by itself. To the right is the menu's (navswipe.js); with the menu open a drag to the left closes that and is not for us.
   With a mouse the same arrow shows next to the message. */
(() => {
  const $ = s => document.querySelector(s), FAR = 56, MAX = 84;
  const ready = () => !$('#tab-posh').classList.contains('hidden') && !document.body.classList.contains('nav-on') && !(window.swipeTaken && window.swipeTaken());
  /* something under the finger that uses a sideways drag itself */
  function own(node, stop) {
    for (let n = node; n && n !== stop; n = n.parentElement) {
      if (n.matches('input, textarea, video, [data-noswipe]')) return true;
      if (n.scrollWidth > n.clientWidth + 2 && /auto|scroll/.test(getComputedStyle(n).overflowX)) return true;
    }
    return false;
  }
  let g = null;
  function back(c) {
    if (!c || !c.on) return;
    c.el.classList.remove('pm-pull', 'pm-far'); c.el.classList.add('pm-back'); c.el.style.transform = '';
    setTimeout(() => c.el.classList.remove('pm-back'), 220);
  }
  document.addEventListener('touchstart', e => {
    back(g); g = null;
    if (e.touches.length !== 1 || !ready()) return;
    const msg = e.target.closest('#poshLog [data-mid]'); if (!msg || own(e.target, msg)) return;
    const sel = getSelection(); if (sel && !sel.isCollapsed) return;
    const card = e.target.closest('[data-cid]'), t = e.touches[0];
    g = {el: card || msg, mid: msg.dataset.mid, cid: card && card.dataset.cid, x0: t.clientX, y0: t.clientY, on: false, far: false};
  }, {passive: true});
  document.addEventListener('touchmove', e => {
    if (!g) return;
    const dx = e.touches[0].clientX - g.x0, dy = e.touches[0].clientY - g.y0;
    if (!g.on) {
      if (Math.abs(dx) < 10 && Math.abs(dy) < 10) return;
      if (dx >= 0 || -dx < Math.abs(dy) * 1.3 || !e.cancelable) { g = null; return; }   // a scroll, or the menu
      g.on = true; g.x0 += dx; g.el.classList.add('pm-pull');
    }
    e.preventDefault();
    const d = Math.max(0, g.x0 - e.touches[0].clientX), x = d < FAR ? d : Math.min(MAX, FAR + (d - FAR) * .3);   // past the point it gets heavy
    g.el.style.transform = `translate3d(${-x}px,0,0)`; g.el.style.setProperty('--pull', Math.min(1, x / FAR).toFixed(2));
    const far = d >= FAR;
    if (far !== g.far) { g.far = far; g.el.classList.toggle('pm-far', far); if (far && window.haptic) haptic('light'); }
  }, {passive: false});
  document.addEventListener('touchend', () => { const c = g; g = null; back(c); if (c && c.on && c.far) poshReply(c.mid, c.cid); }, {passive: true});
  document.addEventListener('touchcancel', () => { back(g); g = null; }, {passive: true});
})();
