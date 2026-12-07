/* Red Tag › Print. The morning job is the queue: every open or in-progress tag that has not been
   printed, all ticked, one button. Reprints (a whole day, or one lost tag) sit beside it.
   Printing from the pop-up marks the tags printed, so they leave the queue. */
const RedTagPrintPage = (() => {
  const TZ = 'Asia/Kuala_Lumpur';
  const EASE = 'cubic-bezier(.65, 0, .35, 1)';
  const esc = value => escapeHtml(String(value ?? ''));
  const today = () => new Intl.DateTimeFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
  const shortDate = key => new Date(key + 'T12:00:00+08:00').toLocaleDateString('en-MY', {timeZone: TZ, day: 'numeric', month: 'short'});
  const moving = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  const tone = status => status === 'Open' ? 'open' : 'progress';
  const label = status => status === 'Action taken · awaiting review' ? 'For review' : status;
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const state = {rows: [], picked: new Set(), seen: new Set(), root: null, timer: 0};

  function row(r) {
    return `<li data-row="${r.id}"><label class="rp-row">
      <input type="checkbox" data-pick="${r.id}" ${state.picked.has(r.id) ? 'checked' : ''}>
      <span class="rp-id">${esc(r.red_tag_id)}</span>
      <span class="rp-what"><strong>${esc(r.hazard)}</strong><small>${esc(r.section)}${r.pic && r.pic !== 'Not recorded' ? ` / ${esc(r.pic)}` : ''}</small></span>
      <span class="rp-date">${esc(shortDate(r.finding_date))}</span>
      <span class="rp-status is-${tone(r.status)}">${esc(label(r.status))}</span>
    </label></li>`;
  }

  function drawQueue({animate = false} = {}) {
    const box = state.root.querySelector('[data-queue]'), n = state.rows.length, k = state.picked.size;
    state.root.querySelector('[data-queue-count]').textContent = n ? plural(n, 'tag') : '';
    if (!n) {
      box.innerHTML = `<div class="rp-empty">${icon('check', 26)}<strong>Everything open is printed</strong><p>New red tags appear here until they are printed.</p></div>`;
    } else {
      box.innerHTML = `<div class="rp-bar"><button type="button" class="rp-toggle" data-toggle>${k === n ? 'Select none' : 'Select all'}</button><span class="rp-picked" aria-live="polite">${k} of ${n} selected</span>
        <button type="button" class="primary-button rp-print" data-print-queue ${k ? '' : 'disabled'}>${icon('tag', 17)} ${k ? `Print ${plural(k, 'tag')}` : 'Select tags to print'}</button></div>
        <ul class="rp-list">${state.rows.map(row).join('')}</ul>`;
    }
    if (!animate || !moving()) return;
    box.querySelectorAll('.rp-list li, .rp-empty').forEach((el, i) => el.animate([{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}],
      {duration: 380, delay: Math.min(i, 14) * 30, easing: EASE, fill: 'backwards'}));
  }

  async function loadQueue({animate = false} = {}) {
    try {
      const {findings} = await api('/api/red-tags?view=unprinted');
      if (!state.root?.isConnected) return;
      // New tags arrive ticked; tags you unticked stay unticked; printed ones drop out.
      const ids = new Set(findings.map(r => r.id));
      findings.forEach(r => { if (!state.seen.has(r.id)) { state.picked.add(r.id); state.seen.add(r.id); } });
      [...state.picked].forEach(id => { if (!ids.has(id)) state.picked.delete(id); });
      const changed = JSON.stringify(findings) !== JSON.stringify(state.rows);
      state.rows = findings;
      if (changed || animate) drawQueue({animate});
      state.root.querySelector('[data-error]').hidden = true;
    } catch (error) {
      const box = state.root?.querySelector('[data-error]');
      if (box) { box.textContent = error.message; box.hidden = false; }
    }
  }

  let searchRun = 0, searchTimer = 0;
  async function search(term) {
    const box = state.root.querySelector('[data-results]'), run = ++searchRun;
    if (term.length < 2) { box.innerHTML = ''; return; }
    try {
      const {findings} = await api('/api/red-tags?q=' + encodeURIComponent(term));
      if (run !== searchRun || !state.root?.isConnected) return;
      box.innerHTML = findings.length
        ? `<ul class="rp-results">${findings.map(r => `<li><span><strong>${esc(r.red_tag_id)}</strong><small>${esc(shortDate(r.finding_date))}, ${esc(r.section)}${r.printed_at ? ', printed before' : ''}</small></span><button type="button" class="secondary-button" data-print-one="${r.id}" data-title="Print ${esc(r.red_tag_id)}">Print</button></li>`).join('')}</ul>`
        : `<p class="rp-quiet">No red tag ID contains “${esc(term)}”.</p>`;
    } catch (error) { if (run === searchRun) box.innerHTML = `<p class="form-error">${esc(error.message)}</p>`; }
  }

  function render() {
    renderSafetyModuleContent(`<div class="page inner-page rp-page">
      <div class="page-heading rp-heading"><div><h1>Print red tags</h1><p>Six tags fit on one A4 sheet. Pressing Print marks them as printed.</p></div></div>
      <div class="rp-layout">
        <section class="rp-card rp-queue" aria-labelledby="rpQueueTitle"><header><h2 id="rpQueueTitle">Not printed yet</h2><span data-queue-count></span></header>
          <p class="rp-quiet">Open and in-progress red tags that have never been printed, oldest first.</p>
          <div data-queue>${SHEUI.skeleton('list', 3, 'Loading the print queue')}</div><p class="form-error" data-error role="alert" hidden></p></section>
        <aside class="rp-side">
          <section class="rp-card" aria-labelledby="rpDayTitle"><h2 id="rpDayTitle">Reprint a day</h2><p class="rp-quiet">Every red tag found on that date, printed or not.</p>
            <div class="rp-inline"><input type="date" data-day max="${today()}" value="${esc(typeof genbaDate === 'string' ? genbaDate : today())}" aria-label="Gemba date"><button type="button" class="secondary-button" data-print-day>Print day</button></div></section>
          <section class="rp-card" aria-labelledby="rpFindTitle"><h2 id="rpFindTitle">Reprint one tag</h2><p class="rp-quiet">For a lost or damaged tag.</p>
            <input type="search" data-find placeholder="Red tag ID, e.g. RT2612-006" aria-label="Search by red tag ID" autocomplete="off"><div data-results aria-live="polite"></div></section>
        </aside>
      </div></div>`);
    state.root = content.querySelector('.rp-page');
    state.rows = [];
    const root = state.root;
    root.addEventListener('change', event => {
      const box = event.target.closest('[data-pick]');
      if (!box) return;
      const id = Number(box.dataset.pick);
      if (box.checked) state.picked.add(id); else state.picked.delete(id);
      const n = state.rows.length, k = state.picked.size;
      root.querySelector('[data-toggle]').textContent = k === n ? 'Select none' : 'Select all';
      root.querySelector('.rp-picked').textContent = `${k} of ${n} selected`;
      const print = root.querySelector('[data-print-queue]');
      print.disabled = !k; print.innerHTML = `${icon('tag', 17)} ${k ? `Print ${plural(k, 'tag')}` : 'Select tags to print'}`;
    });
    root.addEventListener('click', event => {
      if (event.target.closest('[data-toggle]')) {
        const all = state.picked.size !== state.rows.length;
        state.picked = new Set(all ? state.rows.map(r => r.id) : []);
        drawQueue();
        return;
      }
      if (event.target.closest('[data-print-queue]')) {
        const ids = state.rows.map(r => r.id).filter(id => state.picked.has(id));
        if (ids.length) RedTagTracker.openPrint('/api/red-tags/print?ids=' + ids.join(','), `Print ${plural(ids.length, 'red tag')}`);
        return;
      }
      if (event.target.closest('[data-print-day]')) {
        const day = root.querySelector('[data-day]').value;
        if (day) { genbaDate = day; RedTagTracker.openPrint('/api/red-tags/print?date=' + encodeURIComponent(day)); }
        return;
      }
      const one = event.target.closest('[data-print-one]');
      if (one) RedTagTracker.openPrint('/api/red-tags/print?ids=' + one.dataset.printOne, one.dataset.title);
    });
    root.querySelector('[data-find]').addEventListener('input', event => {
      clearTimeout(searchTimer);
      const term = event.target.value.trim();
      searchTimer = setTimeout(() => search(term), 250);
    });
    loadQueue({animate: true});
    clearInterval(state.timer);
    state.timer = setInterval(() => { if (!root.isConnected) clearInterval(state.timer); else if (!document.hidden) loadQueue(); }, 30000);
  }

  document.addEventListener('redtag:printed', () => { if (state.root?.isConnected) loadQueue(); });
  return {render};
})();
