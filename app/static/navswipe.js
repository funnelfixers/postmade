/* The menu sits left of every screen: drag to the right anywhere and it comes along with your finger, drag to the left and it goes.
   A screen with a back arrow goes back first (swipeback.js), and the full-screen editors keep their own gestures.
   Over a row that scrolls sideways the menu only comes once that row is at its start. */
(() => {
  const $ = s => document.querySelector(s), phone = matchMedia('(max-width:899px)');
  const isOpen = () => document.body.classList.contains('nav-on');
  const ready = () => phone.matches && document.body.classList.contains('posh-on') && window.navOpen && !$('#app').classList.contains('hidden');
  /* does something under the finger need this drag itself? 'row' = a sideways row at its start: decide fast, before it starts scrolling */
  function owner(node) {
    let row = '';
    for (let n = node; n && n.nodeType === 1; n = n.parentElement) {
      if (n.matches('input[type=range], video[controls], [data-noswipe], .swipe.open')) return 'own';
      if (n === document.activeElement && n.matches('input, textarea')) return 'own';   // moving the cursor
      if (n.scrollWidth > n.clientWidth + 2 && /auto|scroll/.test(getComputedStyle(n).overflowX)) { if (n.scrollLeft > 1) return 'own'; row = 'row'; }
    }
    return row;
  }
  let g = null, timer;
  document.addEventListener('touchstart', e => {
    if (g && g.on) settle(g.was);   // a second finger: back to where it was
    g = null;
    if (e.touches.length !== 1 || !ready()) return;
    const was = isOpen();
    if (!was && window.swipeTaken()) return;
    const sel = getSelection(); if (sel && !sel.isCollapsed) return;
    const o = owner(e.target); if (o === 'own') return;
    const t = e.touches[0];
    g = {was, min: o ? 4 : 10, x0: t.clientX, y0: t.clientY, on: false, last: [[t.clientX, performance.now()]]};
  }, {passive: true});

  document.addEventListener('touchmove', e => {
    if (!g) return;
    const x = e.touches[0].clientX, dx = x - g.x0, dy = e.touches[0].clientY - g.y0;
    if (!g.on) {
      if (Math.abs(dx) < g.min && Math.abs(dy) < g.min) return;
      if ((g.was ? dx >= 0 : dx <= 0) || Math.abs(dx) < Math.abs(dy) * 1.3 || !e.cancelable) { g = null; return; }   // a scroll, or the other way
      clearTimeout(timer);
      g.on = true; g.w = $('#nav').offsetWidth; g.x0 = x;   // from here on, so it doesn't jump
      document.body.classList.add('nav-drag');
    }
    e.preventDefault();
    g.p = Math.max(0, Math.min(1, (g.was ? 1 : 0) + (x - g.x0) / g.w));
    g.last.push([x, performance.now()]); if (g.last.length > 5) g.last.shift();
    draw(g.p);
  }, {passive: false});

  document.addEventListener('touchend', () => {
    const c = g; g = null; if (!c || !c.on) return;
    const a = c.last[0], b = c.last[c.last.length - 1], v = (b[0] - a[0]) / Math.max(1, performance.now() - a[1]);   // px per ms
    settle(v > .4 ? true : v < -.4 ? false : c.p > (c.was ? .65 : .35), c.was);
  }, {passive: true});
  document.addEventListener('touchcancel', () => { if (g && g.on) settle(g.was, g.was); g = null; }, {passive: true});

  function draw(p) { $('#nav').style.transform = `translate3d(${(p - 1) * 105}%,0,0)`; $('#navShade').style.opacity = p; }
  function settle(on, was = on) {
    const b = document.body;
    b.classList.remove('nav-drag'); b.classList.add('nav-settle'); $('#nav').offsetWidth;   // let the transition start from the finger
    if (on !== was) { if (window.haptic) haptic('light'); if (on && document.activeElement) document.activeElement.blur(); navOpen(on); }
    $('#nav').style.transform = $('#navShade').style.opacity = '';
    clearTimeout(timer); timer = setTimeout(() => b.classList.remove('nav-settle'), 280);
  }
})();
