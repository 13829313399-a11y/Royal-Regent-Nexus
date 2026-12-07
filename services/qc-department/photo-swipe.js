// Only a deliberate single-finger horizontal gesture turns a page.
function bindPhotoSwipe(surface, turn, available = () => true) {
  let start;
  surface.addEventListener('touchstart', event => {
    start = event.touches.length === 1 && !event.target.closest('button,[data-mark-text-index]') &&
      available() && !(window.visualViewport?.scale > 1) ? event.touches[0] : null;
  }, {passive:true});
  surface.addEventListener('touchcancel', () => { start = null; });
  surface.addEventListener('touchend', event => {
    const end = event.changedTouches[0], origin = start;
    start = null;
    if (!origin || event.touches.length || origin.identifier !== end.identifier || !available()) return;
    const dx = end.clientX - origin.clientX, dy = end.clientY - origin.clientY;
    if (Math.abs(dx) < 44 || Math.abs(dx) < 1.5 * Math.abs(dy)) return;
    event.preventDefault(); // A swipe over the backdrop must not become a tap to close.
    turn(dx < 0 ? 1 : -1);
  }, {passive:false});
}
