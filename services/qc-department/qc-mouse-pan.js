/* Mouse gestures for horizontally scrollable tables, including workbook shadow trees. */
(function (win) {
  'use strict';
  if (win.QcMousePan) return;
  const doc = win.document;
  const wrappers = '#wb-grid,.qs-table-scroll,.qis-wrap,.qsum-table-wrap,.qdr-scroll,.qwt-scroll,.qmt-scroll,.qc-scroll,.skim-scroll,.qc-dashboard-table-scroll,.table-wrap,.qwf-table-wrap,.import-confirm-table-wrap';
  const controls = 'input,textarea,select,option,button,a,label,[contenteditable]:not([contenteditable="false"]),[role="button"],[data-column="deleteSelect"],[data-fill-name],.wb-fill-handle,.wb-review-action,.wb-photo,.cell-editor';
  const inner = '.qis-cell,.qis-photos,.qis-po-info,[data-save-status],.qs-date-panel';
  const style = doc.createElement('style');
  style.textContent = '.qc-pan-active,.qc-pan-active *{cursor:grabbing!important;user-select:none!important}';
  doc.head.append(style);

  function findContainer(path) {
    let inTable = false;
    for (const el of path) {
      if (el.tagName === 'TABLE') inTable = true;
      if (!el.matches || el.matches('input,textarea,select,' + inner)) continue;
      if (el === doc.body || el === doc.documentElement || el.scrollWidth <= el.clientWidth + 2) continue;
      if (!['auto', 'scroll'].includes(win.getComputedStyle(el).overflowX)) continue;
      if (el.matches(wrappers) || inTable) return el;
    }
    return null;
  }

  const movements = new WeakMap();
  function stopWheel(el) {
    const motion = movements.get(el);
    if (motion) win.cancelAnimationFrame(motion.frame);
    movements.delete(el);
  }
  function wheelStep(el, delta) {
    const motion = movements.get(el);
    const target = Math.max(0, Math.min(el.scrollWidth - el.clientWidth, (motion?.target ?? el.scrollLeft) + delta));
    if (!motion && Math.abs(target - el.scrollLeft) < 0.5) return false;
    if (win.matchMedia?.('(prefers-reduced-motion: reduce)').matches || !win.requestAnimationFrame) {
      stopWheel(el);
      el.scrollLeft = target;
    } else if (motion) {
      motion.target = target;
    } else {
      const state = { target, frame: 0 };
      const tick = () => {
        const diff = state.target - el.scrollLeft;
        const before = el.scrollLeft;
        el.scrollLeft += diff * 0.30;
        if (!el.isConnected || Math.abs(diff) < 0.8 || el.scrollLeft === before) {
          el.scrollLeft = state.target;
          movements.delete(el);
        } else state.frame = win.requestAnimationFrame(tick);
      };
      state.frame = win.requestAnimationFrame(tick);
      movements.set(el, state);
    }
    return true;
  }
  let pan = null, suppress = null, space = false, spaceTap = null;
  function insideScroller(path, el) {
    return path.slice(0,path.indexOf(el)).some(n => n.matches?.(inner) &&
      ((n.scrollWidth > n.clientWidth + 2 && ['auto','scroll'].includes(win.getComputedStyle(n).overflowX)) ||
       (n.scrollHeight > n.clientHeight + 2 && ['auto','scroll'].includes(win.getComputedStyle(n).overflowY))));
  }
  doc.addEventListener('wheel', e => {
    const path = e.composedPath(), el = findContainer(path);
    if (!el || pan?.active || !e.cancelable) return;
    const nativeWheel = e.ctrlKey || e.metaKey || !e.deltaY || Math.abs(e.deltaX) > Math.abs(e.deltaY);
    const inEditor = path.some(n => n.matches?.('textarea,' + inner) && n.scrollHeight > n.clientHeight + 2);
    const header = path.some(n => n.matches?.('thead,.qis-review-column-head,th[scope="col"]'));
    if (nativeWheel || insideScroller(path,el) || (!e.shiftKey && (inEditor || (!header && el.scrollHeight > el.clientHeight + 2)))) {
      stopWheel(el);
      return;
    }
    const unit = e.deltaMode === 1 ? 36 : e.deltaMode === 2 ? el.clientWidth * 0.8 : 1;
    if (wheelStep(el, e.deltaY * unit * 1.35)) e.preventDefault();
  }, { capture: true, passive: false });

  doc.addEventListener('keydown', e => {
    if (e.code !== 'Space' || e.ctrlKey || e.metaKey || e.altKey || e.composedPath().some(n => n.matches?.(controls))) return;
    space = true;
    if (!findContainer(e.composedPath()) && findContainer([...doc.querySelectorAll(':hover')].reverse())) e.preventDefault();
  }, true);
  function deferSpace(e, action) {
    if (!space || e.code !== 'Space' || !findContainer(e.composedPath())) return false;
    if (!e.repeat) spaceTap = {action, focus:doc.activeElement};
    return true;
  }
  win.addEventListener('keyup', e => {
    if (e.code !== 'Space') return;
    const tap = spaceTap;
    space = false; spaceTap = null;
    if (tap && doc.activeElement === tap.focus) tap.action();
  }, true);
  function down(e) {
    if (e.pointerType !== 'mouse' || ![0, 1, 2].includes(e.button)) return;
    suppress = null;
    const path = e.composedPath(), el = findContainer(path);
    if (!el || pan) return;
    stopWheel(el); // Includes grabbing the native scrollbar during wheel easing.
    if (insideScroller(path,el)) return;
    const box = el.getBoundingClientRect();
    if (e.clientX >= box.left + el.clientLeft + el.clientWidth || e.clientY >= box.top + el.clientTop + el.clientHeight) return;
    if (el.classList.contains('wb-filling') || path.some(n => n.matches?.('[data-fill-name],.wb-fill-handle'))) return;
    if (e.button === 0 && (e.shiftKey || e.ctrlKey || e.metaKey || e.altKey || path.some(n => n.matches?.(controls)))) return;
    pan = { el, id: e.pointerId, button: e.button, free: e.button !== 0 || space, x: e.clientX, y: e.clientY,
      left: el.scrollLeft, top: el.scrollTop, active: false };
    if (e.button === 1) e.preventDefault();
  }
  function move(e) {
    if (!pan || pan.id !== e.pointerId) return;
    const { el, button, free } = pan;
    if (!(e.buttons & [1, 4, 2][button])) { finish(e); return; }
    const dx = e.clientX - pan.x, dy = e.clientY - pan.y;
    if (!pan.active) {
      if (!free && Math.abs(dy) >= 8 && Math.abs(dy) >= Math.abs(dx)) { pan = null; return; }
      if (free ? Math.hypot(dx, dy) < 5 : Math.abs(dx) < 8 || Math.abs(dx) <= Math.abs(dy) * 1.4) return;
      stopWheel(el);
      spaceTap = null;
      pan.active = true;
      if (button === 0) {
        el.dispatchEvent(new Event('qc-pan-start'));
        win.getSelection()?.removeAllRanges();
      }
      el.classList.add('qc-pan-active');
      try { el.setPointerCapture(e.pointerId); } catch { /* Window still tracks release inside the document. */ }
    }
    e.preventDefault();
    el.scrollLeft = pan.left - dx;
    if (free) el.scrollTop = pan.top - dy;
  }
  function finish(e) {
    if (!pan || (e.pointerId != null && e.pointerId !== pan.id)) return;
    const { el, active, button, id } = pan;
    if (e.type === 'pointerup' && active) suppress = { el, button, until: Date.now() + 350 };
    pan = null;
    el.classList.remove('qc-pan-active');
    if (el.hasPointerCapture?.(id)) el.releasePointerCapture(id);
  }
  doc.addEventListener('pointerdown', down, true);
  win.addEventListener('pointermove', move, true);
  win.addEventListener('pointerup', finish, true);
  win.addEventListener('pointercancel', finish, true);
  doc.addEventListener('lostpointercapture', e => {
    if (pan?.active && e.target === pan.el && !pan.el.hasPointerCapture?.(e.pointerId)) finish(e);
  }, true);
  win.addEventListener('blur', e => { finish(e); space = false; spaceTap = suppress = null; });
  win.addEventListener('pagehide', finish);
  function blockRelease(e, button) {
    const gesture = pan?.active ? pan : suppress;
    if (gesture?.button !== button || (gesture === suppress && Date.now() > suppress.until)) return;
    if (!e.composedPath().includes(gesture.el)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (gesture === suppress) suppress = null;
  }
  doc.addEventListener('click', e => { if (e.detail) blockRelease(e, 0); }, true);
  doc.addEventListener('contextmenu', e => blockRelease(e, 2), true);
  doc.addEventListener('auxclick', e => { if (e.button === 1) blockRelease(e, 1); }, true);
  win.QcMousePan = { findContainer, deferSpace, isPanning: () => Boolean(pan?.active) };
})(window);
