/* SSFM Finding Status board for the morning market. Same structure as the team's Excel sheet:
   open (yellow) and closed (green) columns per section, then the gemba table with due dates
   (the matching gemba Tuesday next month), gemba dates, sections, OPEN and CLOSE rows and totals.
   Hovering or focusing a section lights its column in the chart and table and shows details. */
const RedTagMonthly = (() => {
  const TZ = 'Asia/Kuala_Lumpur';
  const EASE = 'cubic-bezier(.65, 0, .35, 1)';
  const esc = value => escapeHtml(String(value ?? ''));
  const state = {month: null, timer: 0, data: null, direction: 0, picked: -1};
  const moving = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  const today = () => new Intl.DateTimeFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
  const thisMonth = () => today().slice(0, 7);
  const shift = (month, by) => { const [y, m] = month.split('-').map(Number); return new Date(Date.UTC(y, m - 1 + by, 1)).toISOString().slice(0, 7); };
  const monthName = month => new Date(month + '-01T00:00:00Z').toLocaleDateString('en-MY', {month: 'long', year: 'numeric', timeZone: 'UTC'});
  /* The month picker lists this month back to January three years ago, newest first, grouped by year. */
  const monthOptions = selected => {
    const now = thisMonth(), first = (Number(now.slice(0, 4)) - 2) + '-01', years = new Map();
    for (let m = now; m >= first; m = shift(m, -1)) {
      if (!years.has(m.slice(0, 4))) years.set(m.slice(0, 4), []);
      years.get(m.slice(0, 4)).push(m);
    }
    if (selected && (selected < first || selected > now)) years.set(selected.slice(0, 4), [selected, ...(years.get(selected.slice(0, 4)) || [])]);
    const label = m => new Date(m + '-01T00:00:00Z').toLocaleDateString('en-MY', {month: 'long', timeZone: 'UTC'});
    return [...years].map(([year, months]) => `<optgroup label="${year}">${months.map(m => `<option value="${m}"${m === selected ? ' selected' : ''}>${label(m)} ${year}</option>`).join('')}</optgroup>`).join('');
  };
  /* Full screen shows the whole board; the toolbar icon flips between enter and exit. */
  const EXPAND = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>';
  const SHRINK = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>';
  const syncPresent = () => document.querySelectorAll('[data-ssfm-present]').forEach(button => {
    const on = Boolean(document.fullscreenElement);
    button.innerHTML = on ? SHRINK : EXPAND;
    button.setAttribute('aria-label', on ? 'Exit full screen' : 'Present full screen');
    button.title = on ? 'Exit full screen' : 'Present full screen';
  });
  document.addEventListener('fullscreenchange', syncPresent);
  const dmy = key => { const [y, m, d] = key.split('-').map(Number); return `${d}/${m}/${y}`; };
  /* Table dates keep the template's d/m/yyyy; the year hides when the columns are too narrow to hold it. */
  const cell = key => { const [y, m, d] = key.split('-').map(Number); return `${d}/${m}<i class="ssfm-yr">/${y}</i>`; };
  const longDate = key => new Date(key + 'T00:00:00Z').toLocaleDateString('en-MY', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC'});
  /* Gemba runs every Tuesday. A finding is due at the same gemba next month: the 1st Tuesday's
     findings at next month's 1st Tuesday, the 2nd at the 2nd, and so on. A 5th Tuesday falls back
     to next month's last Tuesday. 1/12/2026 (1st Tuesday) is due 5/1/2027. */
  const dueKey = key => {
    const [y, m, d] = key.split('-').map(Number), week = Math.ceil(d / 7);
    const first = new Date(Date.UTC(y, m, 1)), offset = (2 - first.getUTCDay() + 7) % 7;
    const days = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(), count = Math.floor((days - 1 - offset) / 7) + 1;
    return new Date(Date.UTC(y, m, 1 + offset + 7 * (Math.min(week, count) - 1))).toISOString().slice(0, 10);
  };
  /* A section is overdue when it still has open tags after the due date of its earliest gemba. */
  const overdue = c => c.open > 0 && c.dates.length > 0 && dueKey(c.dates[0]) < today();
  const rate = (closed, total) => total ? Math.round(closed / total * 100) : 0;

  /* ---------- Summary strip ---------- */
  function summary(data) {
    const total = data.open + data.close, late = data.columns.filter(overdue);
    return `<div class="ssfm-summary">
      <div class="ssfm-stat is-open"><span>Open</span><strong data-count="${data.open}">${data.open}</strong></div>
      <div class="ssfm-stat is-close"><span>Closed</span><strong data-count="${data.close}">${data.close}</strong></div>
      <div class="ssfm-stat"><span>Close rate</span><strong><b data-count="${rate(data.close, total)}">${rate(data.close, total)}</b>%</strong><i class="ssfm-meter" aria-hidden="true"><i data-meter="${rate(data.close, total)}"></i></i></div>
      <div class="ssfm-stat ${late.length ? 'is-late' : ''}"><span>Past due date</span><strong data-count="${late.length}">${late.length}</strong><small>${late.length ? esc(late.map(c => c.label).join(', ')) : 'No section overdue'}</small></div>
    </div>`;
  }

  /* ---------- Chart ---------- */
  function chart(data) {
    const cols = data.columns, max = Math.max(1, ...cols.flatMap(c => [c.open, c.close]));
    const step = max <= 6 ? 1 : max <= 12 ? 2 : max <= 30 ? 5 : max <= 60 ? 10 : 20;
    const top = Math.ceil((max * 1.12) / step) * step;
    const W = 1040, H = 300, left = 40, right = 12, plotTop = 18, plotBottom = 258;
    const band = (W - left - right) / cols.length, bar = Math.min(30, band * 0.27), gap = 5;
    const y = v => plotBottom - (v / top) * (plotBottom - plotTop);
    let grid = '';
    for (let v = 0; v <= top; v += step) grid += `<line x1="${left}" x2="${W - right}" y1="${y(v)}" y2="${y(v)}" class="ssfm-grid${v === 0 ? ' is-base' : ''}"/><text x="${left - 10}" y="${y(v) + 4}" class="ssfm-axis" text-anchor="end">${v}</text>`;
    const groups = cols.map((c, i) => {
      const x0 = left + band * i, mid = x0 + band / 2, xo = mid - gap / 2 - bar, xc = mid + gap / 2;
      const one = (x, v, kind) => `<rect x="${x}" y="${y(v)}" width="${bar}" height="${Math.max(0, plotBottom - y(v))}" rx="3" class="ssfm-bar is-${kind}" data-i="${i}"/><text x="${x + bar / 2}" y="${y(v) - 8}" class="ssfm-value${v ? '' : ' is-zero'}" text-anchor="middle" data-i="${i}">${v}</text>`;
      return `<g class="ssfm-col${overdue(c) ? ' is-late' : ''}" data-col="${i}">
        <rect class="ssfm-hit" x="${x0 + 2}" y="${plotTop - 8}" width="${band - 4}" height="${plotBottom - plotTop + 40}" rx="8" tabindex="0" role="button" aria-expanded="false" aria-label="${esc(c.label)}: ${c.open} open, ${c.close} closed. Show its red tags"/>
        ${one(xo, c.open, 'open')}${one(xc, c.close, 'close')}
        <text x="${mid}" y="${plotBottom + 24}" class="ssfm-cat" text-anchor="middle">${esc(c.label)}</text>
        ${overdue(c) ? `<circle cx="${mid}" cy="${plotBottom + 36}" r="3" class="ssfm-late-dot"/>` : ''}
      </g>`;
    }).join('');
    return `<div class="ssfm-chart-box"><svg class="ssfm-chart" viewBox="0 0 ${W} ${H + 8}" aria-label="Open and closed red tags by section">${grid}${groups}</svg><div class="ssfm-tip" role="status" hidden></div></div>`;
  }

  /* ---------- Table (template layout) ---------- */
  function groups(cols) {
    const out = [];
    cols.forEach((c, i) => {
      const key = c.dates.join(','), last = out[out.length - 1];
      if (last && last.key === key && key) { last.span++; last.cols.push(i); } else out.push({key, dates: c.dates, span: 1, cols: [i]});
    });
    return out;
  }
  function table(data) {
    const cols = data.columns, g = groups(cols), now = today();
    const dd = x => x.dates.length ? x.dates.map(key => { const k = dueKey(key), late = k < now && x.cols.some(i => cols[i].open); return `<span class="${late ? 'is-late' : ''}" title="Due ${dmy(k)}">${cell(k)}</span>`; }).join('') : '<span class="is-none">Not set</span>';
    const cells = (render, extra = '') => cols.map((c, i) => `<td data-col="${i}"${extra}>${render(c)}</td>`).join('');
    return `<div class="ssfm-table-wrap"><table class="ssfm-table"><colgroup><col class="ssfm-col-label">${cols.map(() => '<col>').join('')}<col class="ssfm-col-total"></colgroup>
      <tr class="ssfm-row-dd"><th scope="row">DD</th>${g.map(x => `<td colspan="${x.span}" data-cols="${x.cols.join(' ')}">${dd(x)}</td>`).join('')}<td class="ssfm-blank"></td></tr>
      <tr class="ssfm-row-date"><th scope="row">GEMBA date</th>${g.map(x => `<td colspan="${x.span}" data-cols="${x.cols.join(' ')}">${x.dates.length ? x.dates.map(k => `<span title="Gemba ${dmy(k)}">${cell(k)}</span>`).join('') : '<span class="is-none">-</span>'}</td>`).join('')}<th scope="col" rowspan="2" class="ssfm-total-head">Total</th></tr>
      <tr class="ssfm-row-section"><th scope="row">Section</th>${cols.map((c, i) => `<td data-col="${i}" title="${esc(c.sections.join(', ') || c.label)}">${esc(c.label)}</td>`).join('')}</tr>
      <tr class="ssfm-row-open"><th scope="row"><i></i>OPEN</th>${cells(c => `<b class="${c.open ? '' : 'is-zero'}">${c.open}</b>`)}<td class="ssfm-total">${data.open}</td></tr>
      <tr class="ssfm-row-close"><th scope="row"><i></i>CLOSE</th>${cells(c => `<b class="${c.close ? '' : 'is-zero'}">${c.close}</b>`)}<td class="ssfm-total">${data.close}</td></tr>
    </table></div>`;
  }

  /* ---------- Hover / focus details, linked across chart and table ---------- */
  function details(c) {
    const total = c.open + c.close;
    const dates = c.dates.length ? c.dates.map(k => `<li><span>${esc(longDate(k))}</span><span class="${overdue(c) && dueKey(k) < today() ? 'is-late' : ''}">Due ${esc(dmy(dueKey(k)))}</span></li>`).join('') : '<li><span>No gemba this month</span></li>';
    return `<header><strong>${esc(c.label)}</strong>${overdue(c) ? '<em>Past due date</em>' : ''}</header>
      ${c.sections.length && c.sections.join() !== c.label ? `<p>${esc(c.sections.join(', '))}</p>` : ''}
      <dl><div class="is-open"><dt>Open</dt><dd>${c.open}</dd></div><div class="is-close"><dt>Closed</dt><dd>${c.close}</dd></div><div><dt>Close rate</dt><dd>${total ? rate(c.close, total) + '%' : '-'}</dd></div></dl>
      <ul>${dates}</ul>${c.tags.length ? `<footer>Click to see the ${c.tags.length === 1 ? 'red tag' : c.tags.length + ' red tags'}</footer>` : ''}`;
  }

  /* ---------- The red tags behind a section: click a bar or column to list them ---------- */
  const closed = status => ['Resolved', 'Closed'].includes(status);
  function tagRow(t) {
    const tone = closed(t.status) ? 'close' : t.status === 'Open' ? 'open' : 'progress';
    return `<li><button type="button" class="ssfm-tag" data-tag="${t.id}">
      <span class="ssfm-tag-id">${esc(t.red_tag_id)}</span>
      <span class="ssfm-tag-hazard">${esc(t.hazard)}</span>
      <span class="ssfm-tag-meta">${esc(longDate(t.finding_date))}${t.pic && t.pic !== 'Not recorded' ? ` <span aria-hidden="true">/</span> ${esc(t.pic)}` : ''}</span>
      <span class="ssfm-tag-status is-${tone}">${esc(t.status === 'Action taken · awaiting review' ? 'Awaiting review' : t.status)}</span>
      <svg class="ssfm-tag-go" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5"/></svg>
    </button></li>`;
  }
  function tagList(c) {
    const open = c.tags.filter(t => !closed(t.status)), done = c.tags.filter(t => closed(t.status));
    const block = (label, rows, tone) => rows.length ? `<div class="ssfm-tag-group is-${tone}"><h4>${label} <span>${rows.length}</span></h4><ul>${rows.map(tagRow).join('')}</ul></div>` : '';
    return `<div class="ssfm-tags-inner"><header><div><h3>${esc(c.label)} red tags</h3><p>${esc(c.sections.join(', ') || c.label)}, ${esc(monthName(state.data.month))}. Select a red tag to open it.</p></div>
      <button type="button" class="ssfm-tags-close" data-tags-close aria-label="Close the list"><svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg></button></header>
      ${c.tags.length ? block('Open', open, 'open') + block('Closed', done, 'close') : '<p class="ssfm-tags-empty">No red tags in this section this month.</p>'}</div>`;
  }
  function pickSection(root, i, {quiet = false} = {}) {
    const sheet = root.querySelector('.ssfm-sheet'), panel = sheet.querySelector('[data-ssfm-tags]');
    const same = i === state.picked && !quiet;
    state.picked = same ? -1 : i;
    sheet.querySelectorAll('[data-col]').forEach(el => el.classList.toggle('is-picked', Number(el.dataset.col) === state.picked));
    sheet.querySelectorAll('.ssfm-hit').forEach(el => el.setAttribute('aria-expanded', String(Number(el.closest('[data-col]').dataset.col) === state.picked)));
    const from = panel.offsetHeight;
    if (state.picked < 0) panel.innerHTML = '';
    else panel.innerHTML = tagList(state.data.columns[state.picked]);
    panel.classList.toggle('is-open', state.picked >= 0);
    if (quiet || !moving()) return;
    const to = panel.offsetHeight;
    panel.animate([{height: from + 'px'}, {height: to + 'px'}], {duration: 460, easing: EASE});
    panel.querySelectorAll('.ssfm-tag-group li').forEach((li, n) => li.animate([{opacity: 0, transform: 'translateY(6px)'}, {opacity: 1, transform: 'none'}], {duration: 360, delay: 120 + Math.min(n, 12) * 35, easing: EASE, fill: 'backwards'}));
    if (state.picked >= 0 && !same) requestAnimationFrame(() => { const r = panel.getBoundingClientRect(); if (r.bottom > innerHeight) panel.scrollIntoView({block: 'nearest', behavior: 'smooth'}); });
  }
  function openTag(id) {
    const show = () => typeof genbaDetail === 'function' ? genbaDetail(id) : (location.hash = '#/red-tag/' + id);
    if (document.fullscreenElement) document.exitFullscreen().then(show, show); else show();
  }
  function bindHover(root) {
    const sheet = root.querySelector('.ssfm-sheet');
    if (sheet.dataset.bound) return;
    sheet.dataset.bound = '1';
    const box = () => sheet.querySelector('.ssfm-chart-box'), tipEl = () => sheet.querySelector('.ssfm-tip');
    let hot = -1;
    sheet.addEventListener('ssfm:redraw', () => { hot = -1; });
    const light = i => {
      if (i === hot) return;
      hot = i;
      sheet.classList.toggle('has-hot', i >= 0);
      sheet.querySelectorAll('[data-col]').forEach(el => el.classList.toggle('is-hot', Number(el.dataset.col) === i));
      sheet.querySelectorAll('[data-cols]').forEach(el => el.classList.toggle('is-hot', el.dataset.cols.split(' ').map(Number).includes(i)));
      const tip = tipEl();
      if (i < 0) { tip.classList.remove('is-shown'); return; }
      tip.innerHTML = details(state.data.columns[i]); tip.hidden = false;
      const hit = box().querySelector(`.ssfm-col[data-col="${i}"] .ssfm-hit`).getBoundingClientRect(), frame = box().getBoundingClientRect();
      const x = hit.left - frame.left + hit.width / 2, w = tip.offsetWidth;
      tip.style.left = Math.min(frame.width - w - 8, Math.max(8, x - w / 2)) + 'px';
      requestAnimationFrame(() => tip.classList.add('is-shown'));
    };
    const pick = event => { const el = event.target.closest('[data-col], [data-cols]'); return el ? Number(el.dataset.col ?? el.dataset.cols.split(' ')[0]) : -1; };
    sheet.addEventListener('pointerover', event => light(pick(event)));
    sheet.addEventListener('pointerleave', () => light(-1));
    sheet.addEventListener('focusin', event => light(pick(event)));
    sheet.addEventListener('focusout', event => { if (!sheet.contains(event.relatedTarget)) light(-1); });
    sheet.addEventListener('click', event => {
      const tag = event.target.closest('[data-tag]');
      if (tag) return openTag(tag.dataset.tag);
      if (event.target.closest('[data-tags-close]')) { pickSection(root, state.picked); return; }
      const col = event.target.closest('.ssfm-col[data-col], .ssfm-table td[data-col]');
      if (col) pickSection(root, Number(col.dataset.col));
    });
    sheet.addEventListener('keydown', event => {
      if (event.target.classList.contains('ssfm-hit') && ['Enter', ' '].includes(event.key)) { event.preventDefault(); pickSection(root, Number(event.target.closest('[data-col]').dataset.col)); return; }
      if (!event.target.classList.contains('ssfm-hit') || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      const hits = [...sheet.querySelectorAll('.ssfm-hit')], i = hits.indexOf(event.target) + (event.key === 'ArrowRight' ? 1 : -1);
      hits[Math.max(0, Math.min(hits.length - 1, i))].focus();
    });
  }

  /* ---------- Motion: bars rise in turn, numbers count up, the meter fills ---------- */
  function animate(root, entrance, run = true) {
    const sheet = root.querySelector('.ssfm-sheet');
    requestAnimationFrame(() => sheet.querySelectorAll('[data-meter]').forEach(el => el.style.setProperty('--v', el.dataset.meter / 100)));
    if (!moving() || !run) return;
    sheet.querySelectorAll('.ssfm-bar').forEach(bar => {
      const i = Number(bar.dataset.i), kind = bar.classList.contains('is-close') ? 1 : 0;
      bar.animate([{transform: 'scaleY(0)'}, {transform: 'scaleY(1)'}], {duration: 720, delay: 120 + i * 55 + kind * 70, easing: EASE, fill: 'backwards'});
    });
    sheet.querySelectorAll('.ssfm-value').forEach(label => label.animate([{opacity: 0, transform: 'translateY(6px)'}, {opacity: 1, transform: 'none'}], {duration: 380, delay: 560 + Number(label.dataset.i) * 55, easing: EASE, fill: 'backwards'}));
    sheet.querySelectorAll('[data-count]').forEach(el => {
      const end = Number(el.dataset.count), start = performance.now(), length = 900;
      const tick = now => { const t = Math.min(1, (now - start) / length), e = t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2; el.textContent = Math.round(end * e); if (t < 1) requestAnimationFrame(tick); };
      el.textContent = '0'; requestAnimationFrame(tick);
    });
    sheet.querySelectorAll('.ssfm-table tr').forEach((row, i) => row.animate([{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}], {duration: 420, delay: 200 + i * 60, easing: EASE, fill: 'backwards'}));
    if (entrance) sheet.animate([{opacity: 0, transform: `translateX(${entrance * 24}px)`}, {opacity: 1, transform: 'none'}], {duration: 420, easing: EASE});
  }

  function draw(root, {animated = true} = {}) {
    const sheet = root.querySelector('.ssfm-sheet'), data = state.data;
    sheet.removeAttribute('aria-busy');
    sheet.innerHTML = `<header class="ssfm-head"><div><h2>SSFM Finding Status</h2><p>Red tag gemba, ${esc(monthName(data.month))}</p></div>
      <ul class="ssfm-legend"><li class="is-open"><i></i>Open</li><li class="is-close"><i></i>Closed</li><li class="is-late"><i></i>Past due date</li></ul></header>
      ${summary(data)}${chart(data)}${table(data)}
      <section class="ssfm-tags" data-ssfm-tags aria-live="polite"></section>
      <p class="ssfm-tags-hint">Click a section in the chart or table to see its red tags.</p>`;
    sheet.dispatchEvent(new Event('ssfm:redraw'));
    /* Each section column keeps room for a full date; below that the table scrolls instead of squeezing. */
    const grid = sheet.querySelector('.ssfm-table'), n = data.columns.length;
    grid.style.setProperty('--ssfm-cols', n);
    state.fit?.disconnect();
    /* Label + total columns plus about 76px per section are needed for a full date. */
    const room = 152 + n * 76, fit = () => grid.classList.toggle('is-compact', grid.parentElement.clientWidth < room);
    fit();
    if (window.ResizeObserver) { state.fit = new ResizeObserver(fit); state.fit.observe(grid.parentElement); }
    const pick = root.querySelector('[data-ssfm-month]');
    if (![...pick.options].some(o => o.value === state.month)) pick.innerHTML = monthOptions(state.month);
    pick.value = state.month;
    root.querySelector('[data-ssfm-next]').disabled = state.month >= thisMonth();
    root.querySelector('[data-ssfm-updated]').textContent = 'Updated ' + new Date().toLocaleTimeString('en-MY', {timeZone: TZ, hour: 'numeric', minute: '2-digit'});
    bindHover(root);
    /* A refresh keeps the open list; a new month starts closed. */
    if (state.picked >= 0 && state.picked < data.columns.length) pickSection(root, state.picked, {quiet: true}); else state.picked = -1;
    animate(root, state.direction, animated);
  }

  async function load(root, quiet = false) {
    const asked = state.month;
    try {
      const data = await api('/api/red-tags/monthly?month=' + asked);
      if (!root.isConnected || asked !== state.month) return;
      const changed = JSON.stringify(data) !== JSON.stringify(state.data);
      if (quiet && !changed) { root.querySelector('[data-ssfm-updated]').textContent = 'Updated ' + new Date().toLocaleTimeString('en-MY', {timeZone: TZ, hour: 'numeric', minute: '2-digit'}); return; }
      state.data = data; draw(root, {animated: !quiet});
      state.direction = 0;
      root.querySelector('.form-error').hidden = true;
    } catch (error) {
      const box = root.querySelector('.form-error'); box.textContent = error.message; box.hidden = false;
    }
  }

  /* The board itself: month steps, the sheet and its note. Used on its own page and at the top of
     the Red Tag dashboard, where it is the main view. */
  function mount(host, {embedded = false} = {}) {
    const title = embedded ? 'h2' : 'h1';
    host.innerHTML = `<div class="ssfm-board${embedded ? ' is-embedded' : ''}"><div class="ssfm-toolbar"><div class="ssfm-month"><button type="button" class="ssfm-step" data-ssfm-prev aria-label="Previous month">${icon('chevron', 18)}</button><${title} class="ssfm-month-title"><select class="ssfm-month-pick" data-ssfm-month aria-label="Choose a month">${monthOptions(state.month || thisMonth())}</select></${title}><button type="button" class="ssfm-step" data-ssfm-next aria-label="Next month">${icon('chevron', 18)}</button></div>
      <span class="ssfm-updated" data-ssfm-updated></span><button type="button" class="ssfm-step ssfm-present" data-ssfm-present aria-label="Present full screen" title="Present full screen">${EXPAND}</button></div>
      <section class="ssfm-sheet" aria-busy="true">${SHEUI.skeleton('cards', 1, 'Loading the board')}</section>
      <p class="ssfm-note">Counts red tags by gemba date. DD is the due date: the same gemba Tuesday next month. Hover a section for details. The board refreshes every minute.</p>
      <p class="form-error" role="alert" hidden></p></div>`;
    state.month = state.month || thisMonth();
    const root = host.querySelector('.ssfm-board');
    const go = by => { state.month = shift(state.month, by); state.direction = by; state.picked = -1; load(root); };
    root.querySelector('[data-ssfm-prev]').onclick = () => go(-1);
    root.querySelector('[data-ssfm-next]').onclick = () => go(1);
    root.querySelector('[data-ssfm-month]').onchange = event => {
      const month = event.target.value;
      if (month === state.month) return;
      state.direction = month > state.month ? 1 : -1; state.month = month; state.picked = -1; load(root);
    };
    root.querySelector('[data-ssfm-present]').onclick = () => {
      const sheet = root.querySelector('.ssfm-sheet');
      if (document.fullscreenElement) document.exitFullscreen(); else sheet.requestFullscreen?.().catch(() => {});
    };
    state.data = null; state.direction = 0; state.picked = -1;
    load(root);
    clearInterval(state.timer);
    state.timer = setInterval(() => {
      if (!root.isConnected) { clearInterval(state.timer); return; }
      if (!document.hidden) load(root, true);
    }, 60000);
  }

  function render() {
    // The module shell keeps the page's class and children, not its attributes: mount inside a child.
    renderSafetyModuleContent('<div class="page inner-page ssfm-page"><div data-ssfm-host></div></div>');
    mount(content.querySelector('[data-ssfm-host]'));
  }

  return {render, mount};
})();
