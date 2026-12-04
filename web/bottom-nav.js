/* Collapsible mobile tab bar. Scrolling down past 6px minimizes the bar to its icons
   (labels fold away); scrolling up, reaching the top, tapping the bar or moving keyboard
   focus into it brings it back. The sliding highlight (design-system.js) follows the
   active tab while the bar resizes. Behaviour modelled on Animate UI's BottomNavigation
   with scrollBehavior="minimize". */
(function () {
  const THRESHOLD = 6, DURATION = 420;
  function init() {
    const bar = document.getElementById('mobileTabbar');
    if (!bar || bar.dataset.collapsible) return;
    bar.dataset.collapsible = '1';
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let lastY = window.scrollY, travel = 0, minimized = false, frame = 0;

    // Keep the highlight box glued to the active tab while sizes ease.
    function follow() {
      cancelAnimationFrame(frame);
      const until = performance.now() + (reduced.matches ? 0 : DURATION);
      const step = () => {
        const box = bar.querySelector('.ds-tab-box'), tab = bar.querySelector('.mobile-tab.active');
        if (box && tab && tab.offsetWidth) {
          box.style.transition = 'none';
          box.style.width = tab.offsetWidth + 'px';
          box.style.height = tab.offsetHeight + 'px';
          box.style.transform = `translate(${tab.offsetLeft}px, ${tab.offsetTop}px)`;
        }
        if (performance.now() < until) frame = requestAnimationFrame(step);
        else if (box) requestAnimationFrame(() => { box.style.transition = ''; });
      };
      step();
    }

    function set(next) {
      if (next === minimized) return;
      minimized = next;
      bar.toggleAttribute('data-minimized', next);
      bar.querySelectorAll('.mobile-tab').forEach(tab => tab.toggleAttribute('data-minimized', next));
      follow();
    }

    window.addEventListener('scroll', () => {
      const y = Math.max(0, window.scrollY), delta = y - lastY;
      lastY = y;
      if (y <= THRESHOLD) { travel = 0; set(false); return; }
      // Ignore tiny jitters; act once the page has moved 6px in one direction.
      travel = Math.sign(delta) === Math.sign(travel) ? travel + delta : delta;
      if (travel > THRESHOLD) set(true);
      else if (travel < -THRESHOLD) set(false);
    }, {passive: true});

    // A tap on the minimized bar grows it; a tap on a tab also navigates in the same move.
    bar.addEventListener('pointerdown', () => set(false));
    bar.addEventListener('focusin', () => set(false));
    // Route changes re-render tabs; keep their minimized state in step.
    new MutationObserver(() => {
      bar.querySelectorAll('.mobile-tab').forEach(tab => tab.toggleAttribute('data-minimized', minimized));
    }).observe(bar, {childList: true});
    window.addEventListener('hashchange', () => { lastY = window.scrollY; travel = 0; set(false); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
