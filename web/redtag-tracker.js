/* Red Tag overview: the same month calendar as patrol tracking, one tick per red tag,
   next to the follow-up list. Phones get the list only. Tags imported from AppSheet carry
   a stamp. The print bar prints the tags of the chosen day. */
const RedTagTracker = (() => {
  const TZ = 'Asia/Kuala_Lumpur';
  const esc = value => escapeHtml(String(value ?? ''));
  const dayKey = new Intl.DateTimeFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'});
  const today = () => dayKey.format(new Date());
  const noon = key => new Date(key + 'T12:00:00+08:00');
  const fmt = (key, options) => noon(key).toLocaleDateString('en-MY', {timeZone: TZ, ...options});
  const synced = seconds => new Date(seconds * 1000).toLocaleString('en-MY', {timeZone: TZ, day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit'});
  const closed = status => ['Resolved', 'Closed'].includes(status);
  /* Red Tag statuses fold into the patrol tracker's three hues. */
  const tone = status => closed(status) ? 'resolved' : status === 'Open' ? 'open' : 'action_taken';
  const short = status => status === 'Action taken · awaiting review' ? 'For review' : status;
  const canPrint = () => currentUser?.role !== 'safety_committee';
  const view = {month: null, day: null, monthData: null, openData: null, root: null, busy: false, queued: false, snapshot: '', error: ''};

  const IMPORT_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v12M7 10l5 5 5-5M4 20h16"/></svg>';
  /* The import stamp, shared with the detail panel and the records table. */
  function stamp(finding) {
    if (!finding?.imported) return '';
    const when = finding.imported_at || finding.source?.synced_at;
    return `<span class="rt-stamp" title="Imported from AppSheet${when ? ' · last synced ' + esc(synced(when)) : ''}">${IMPORT_ICON}AppSheet</span>`;
  }

  function monthStart(date) {
    const [year, month] = dayKey.format(date).split('-').map(Number);
    return {year, month: month - 1};
  }
  const pad = n => String(n).padStart(2, '0');
  function monthRange({year, month}) {
    const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    return {start: `${year}-${pad(month + 1)}-01`, end: `${year}-${pad(month + 1)}-${pad(last)}`};
  }

  function photo(url, kind) {
    if (!url) return `<span class="pt-photo pt-photo-empty">${kind === 'After' ? 'No fix photo yet' : 'No photo'}</span>`;
    return `<a class="pt-photo" href="${esc(url)}" target="_blank" rel="noopener" aria-label="Open ${kind.toLowerCase()} photo"><img src="${esc(url)}" alt="${kind} photo" loading="lazy"></a>`;
  }

  function card(r) {
    const t = tone(r.status);
    const update = !closed(r.status) && (['admin', 'executive'].includes(currentUser?.role) || r.user_id === currentUser?.id || r.assigned_user_id === currentUser?.id);
    return `<article class="pt-item rt-item is-${t}" data-rt-card="${esc(r.id)}">
      <div class="pt-item-copy"><p class="rt-line"><strong class="rt-id">${esc(r.red_tag_id)}</strong>${r.rank ? `<span class="rt-chip">Rank ${esc(r.rank)}</span>` : ''}${r.type_of_stop ? `<span class="rt-chip">${esc(r.type_of_stop)}</span>` : ''}${stamp(r)}</p>
        <p class="pt-item-label rt-hazard">${esc(r.hazard)}</p>
        <dl class="rt-meta"><div><dt>Area</dt><dd>${esc(r.section)}${r.machine && r.machine !== 'Not recorded' ? `, ${esc(r.machine)}` : ''}</dd></div><div><dt>PIC</dt><dd>${esc(r.pic)}</dd></div></dl></div>
      <div class="pt-evidence"><figure><figcaption>Before</figcaption>${photo(`/api/red-tags/${r.id}/photo`, 'Before')}</figure><figure><figcaption>After</figcaption>${photo(r.after_url, 'After')}</figure></div>
      <div class="pt-item-side"><span class="patrol-status patrol-status-${t}">${esc(short(r.status))}</span><button type="button" class="${update ? 'primary-button' : 'secondary-button'}" data-genba-id="${esc(r.id)}">${update ? 'Update' : 'View'}</button></div>
    </article>`;
  }

  function groups(rows) {
    const byDay = new Map();
    rows.forEach(r => { if (!byDay.has(r.finding_date)) byDay.set(r.finding_date, []); byDay.get(r.finding_date).push(r); });
    return [...byDay].map(([key, items]) => `<section class="pt-group"><header><h4>${esc(fmt(key, {weekday: 'short', day: 'numeric', month: 'short', year: 'numeric'}))}</h4><span>${items.length} ${items.length === 1 ? 'tag' : 'tags'}</span></header>${items.map(card).join('')}</section>`).join('');
  }

  function calendar() {
    const {year, month} = view.month;
    const days = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const lead = (new Date(Date.UTC(year, month, 1)).getUTCDay() + 6) % 7;
    const now = today(), byDay = {};
    (view.monthData || []).forEach(r => (byDay[r.finding_date] ||= []).push(r));
    const order = ['open', 'action_taken', 'resolved'];
    const cells = Array.from({length: lead}, () => '<span class="pt-day pt-day-blank" aria-hidden="true"></span>');
    for (let d = 1; d <= days; d++) {
      const key = `${year}-${pad(month + 1)}-${pad(d)}`;
      const items = (byDay[key] || []).slice().sort((a, b) => order.indexOf(tone(a.status)) - order.indexOf(tone(b.status)));
      const open = items.filter(r => !closed(r.status)).length;
      const summary = items.length ? `${items.length} red ${items.length === 1 ? 'tag' : 'tags'}, ${open} still open` : 'no red tags';
      const ticks = items.length ? `<span class="pt-ticks">${items.slice(0, 8).map((r, i) => `<i class="is-${tone(r.status)}" data-i="${i}"></i>`).join('')}${items.length > 8 ? `<b>+${items.length - 8}</b>` : ''}</span>` : '';
      const classes = ['pt-day', open ? 'has-open' : '', key === now ? 'is-today' : '', key > now ? 'is-future' : ''].filter(Boolean).join(' ');
      cells.push(`<button type="button" class="${classes}" data-rt-day="${key}" aria-pressed="${view.day === key}" aria-label="${esc(fmt(key, {day: 'numeric', month: 'long'}))}: ${summary}" ${key > now ? 'disabled' : ''}><span class="pt-day-num">${d}</span>${ticks}</button>`);
    }
    return cells.join('');
  }

  function monthTitle() {
    return new Date(Date.UTC(view.month.year, view.month.month, 1)).toLocaleDateString('en-MY', {month: 'long', year: 'numeric', timeZone: 'UTC'});
  }
  function atCurrentMonth() {
    const now = monthStart(new Date());
    return view.month.year === now.year && view.month.month === now.month;
  }

  function tools() {
    if (!canPrint()) return '';
    const manager = ['admin', 'executive'].includes(currentUser?.role);
    return `<div class="rt-tools"><label class="rt-print-date">Print tags for<input type="date" data-rt-print-date max="${today()}" value="${esc(genbaDate)}"></label>
      <a class="primary-button" data-redtag-print target="_blank" rel="noopener">${icon('tag', 17)} Print tags</a><a class="secondary-button" data-redtag-export>Export CSV</a>
      ${manager ? `<span class="rt-tools-end"><a class="secondary-button rt-desktop-only" href="#/red-tag-dashboard">Dashboard</a><button type="button" class="secondary-button rt-desktop-only" data-redtag-manage>Sections &amp; PICs</button></span>` : ''}</div>`;
  }
  function frame() {
    return `${tools()}<div class="pt rt"><div class="pt-cal"><div class="pt-cal-head"><button type="button" data-rt-month="-1" aria-label="Previous month">${icon('chevron', 18)}</button><h3 aria-live="polite"></h3><button type="button" data-rt-month="1" aria-label="Next month">${icon('chevron', 18)}</button></div>
      <div class="pt-cal-weekdays">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<abbr class="pt-weekday" title="${d}">${d[0]}</abbr>`).join('')}</div>
      <div class="pt-cal-viewport"><div class="pt-cal-grid"></div></div>
      <ul class="pt-legend"><li><i class="is-open"></i>Open</li><li><i class="is-action_taken"></i>In progress or for review</li><li><i class="is-resolved"></i>Closed</li></ul></div>
      <div class="pt-list" aria-live="polite"></div></div><p class="form-error" role="alert" hidden></p>`;
  }

  function list() {
    if (view.day) {
      const items = (view.monthData || []).filter(r => r.finding_date === view.day);
      const open = items.filter(r => !closed(r.status)).length, printed = items.filter(r => r.printed_at).length;
      const note = items.length ? `${items.length} red ${items.length === 1 ? 'tag' : 'tags'}, ${open ? `${open} still open` : 'all closed'}. ${printed === items.length ? 'All printed.' : `${items.length - printed} not printed yet.`}` : 'No red tags were recorded on this day.';
      const print = items.length && canPrint() ? `<a class="secondary-button" href="/api/red-tags/print?date=${esc(view.day)}" target="_blank" rel="noopener">Print this day</a>` : '';
      return `<div class="pt-list-head"><div><h3>${esc(fmt(view.day, {weekday: 'long', day: 'numeric', month: 'long'}))}</h3><p>${note}</p></div><div class="rt-head-actions">${print}<button type="button" class="secondary-button" data-rt-day="">Show all open tags</button></div></div>${items.map(card).join('')}`;
    }
    const items = (view.openData || []).slice().sort((a, b) => a.finding_date.localeCompare(b.finding_date) || a.id - b.id);
    const review = items.filter(r => r.status === 'Action taken · awaiting review').length;
    const note = items.length ? `${items.length} open ${items.length === 1 ? 'tag' : 'tags'}, oldest first${review ? `. ${review} waiting for SHE to verify` : ''}.` : 'Every red tag is closed.';
    return `<div class="pt-list-head"><div><h3>Needs follow-up</h3><p>${note}</p></div></div>${items.length ? groups(items) : `<div class="pt-empty">${icon('check', 26)}<strong>All caught up</strong></div>`}`;
  }

  /* ---------- Drawing ---------- */
  const EASE = 'cubic-bezier(.65, 0, .35, 1)';
  const moving = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  function ensureFrame() {
    if (view.root.querySelector(':scope > .rt')) return;
    view.root.innerHTML = frame();
    syncTools();
  }
  function syncTools() {
    const date = view.root.querySelector('[data-rt-print-date]');
    if (!date) return;
    date.value = genbaDate;
    view.root.querySelector('[data-redtag-print]').href = '/api/red-tags/print?date=' + encodeURIComponent(genbaDate);
    view.root.querySelector('[data-redtag-export]').href = '/api/red-tags/export?date=' + encodeURIComponent(genbaDate);
  }

  function drawCalendar({direction = 0, ticks = false} = {}) {
    const title = view.root.querySelector('.pt-cal-head h3'), grid = view.root.querySelector('.pt-cal-grid');
    title.textContent = monthTitle();
    view.root.querySelector('[data-rt-month="1"]').disabled = atCurrentMonth();
    grid.innerHTML = calendar();
    grid.querySelectorAll('[data-i]').forEach(tick => { tick.style.setProperty('--i', tick.getAttribute('data-i')); tick.removeAttribute('data-i'); });
    if (!moving()) return;
    if (direction) {
      grid.animate([{opacity: 0, transform: `translateX(${direction * 32}px)`}, {opacity: 1, transform: 'none'}], {duration: 380, easing: EASE});
      title.animate([{opacity: 0, transform: `translateX(${direction * 14}px)`}, {opacity: 1, transform: 'none'}], {duration: 380, easing: EASE});
    }
    if (ticks) { grid.classList.remove('is-growing'); void grid.offsetWidth; grid.classList.add('is-growing'); setTimeout(() => grid.classList.remove('is-growing'), 900); }
  }

  function drawList(stagger = false) {
    const box = view.root.querySelector('.pt-list');
    box.innerHTML = list();
    if (!stagger || !moving()) return;
    box.querySelectorAll('.pt-list-head, .pt-group > header, .pt-item, .pt-empty').forEach((el, i) => {
      el.animate([{opacity: 0, transform: 'translateY(12px)'}, {opacity: 1, transform: 'none'}],
        {duration: 420, delay: Math.min(i, 12) * 45, easing: EASE, fill: 'backwards'});
    });
  }

  function drawError() {
    const box = view.root.querySelector(':scope > .form-error');
    box.textContent = view.error; box.hidden = !view.error;
  }

  function selectDay(key) {
    view.day = key && view.day !== key ? key : null;
    if (view.day) { genbaDate = view.day; syncTools(); }
    view.root.querySelectorAll('.pt-day[data-rt-day]').forEach(cell => cell.setAttribute('aria-pressed', String(cell.dataset.rtDay === view.day)));
    drawList(true);
    view.root.querySelector('.pt-list-head')?.scrollIntoView({block: 'nearest', behavior: moving() ? 'smooth' : 'auto'});
  }

  async function load({first = false, month = false} = {}) {
    if (!view.root?.isConnected) return;
    if (view.busy) { view.queued = true; return; }
    view.busy = true;
    const asked = JSON.stringify(view.month);
    try {
      const {start, end} = monthRange(view.month);
      const [monthData, openData] = await Promise.all([api(`/api/red-tags?start=${start}&end=${end}`), api('/api/red-tags?view=active')]);
      if (!view.root?.isConnected || asked !== JSON.stringify(view.month)) return;
      const snapshot = JSON.stringify([view.month, monthData.findings, openData.findings]);
      view.error = '';
      if (snapshot !== view.snapshot) {
        Object.assign(view, {monthData: monthData.findings, openData: openData.findings, snapshot});
        ensureFrame();
        drawCalendar({ticks: first || month});
        drawList(first || (month && Boolean(view.day)));
      }
      drawError();
    } catch (error) {
      view.error = error.message;
      if (view.root.querySelector('.rt')) drawError(); else view.root.innerHTML = `<p class="form-error" role="alert">${esc(error.message)}</p>`;
    } finally { view.busy = false; if (view.queued) { view.queued = false; load({month: true}); } }
  }

  function mount(root) {
    const fresh = view.root !== root;
    view.root = root;
    if (fresh || !view.month) { view.month = monthStart(new Date()); view.day = null; view.snapshot = ''; root.innerHTML = SHEUI.skeleton('list', 3, 'Loading red tags'); }
    if (root.dataset.rtBound) return load({first: fresh});
    root.dataset.rtBound = 'true';
    root.addEventListener('click', event => {
      const step = event.target.closest('[data-rt-month]');
      if (step) {
        const direction = Number(step.dataset.rtMonth);
        const date = new Date(Date.UTC(view.month.year, view.month.month + direction, 1));
        const hadDay = Boolean(view.day);
        view.month = {year: date.getUTCFullYear(), month: date.getUTCMonth()}; view.day = null; view.monthData = null; view.snapshot = '';
        drawCalendar({direction});
        if (hadDay) drawList(true);
        load({month: true});
        return;
      }
      const day = event.target.closest('[data-rt-day]');
      if (day) { selectDay(day.dataset.rtDay); return; }
      const open = event.target.closest('[data-genba-id]');
      if (open) { genbaDetail(open.dataset.genbaId); return; }
      const manage = event.target.closest('[data-redtag-manage]');
      if (manage) openSections(manage);
    });
    root.addEventListener('change', event => {
      if (!event.target.matches('[data-rt-print-date]')) return;
      if (event.target.value) genbaDate = event.target.value;
      syncTools();
    });
    return load({first: true});
  }

  async function openSections(button) {
    button.disabled = true;
    try { genbaSettings = await api('/api/red-tags/settings'); if (view.root?.isConnected) genbaMaster(); }
    catch (error) { view.error = error.message; drawError(); }
    finally { button.disabled = false; }
  }

  function refresh() { if (view.root?.isConnected) load(); }

  /* ---------- Print popup: any print link in the app opens the A4 sheet here, not in a new tab ---------- */
  let printer = null;
  function printDialog() {
    if (printer) return printer;
    printer = document.createElement('dialog');
    printer.className = 'rt-printer';
    printer.setAttribute('aria-labelledby', 'rtPrinterTitle');
    printer.innerHTML = `<header class="rt-printer-head"><div><h2 id="rtPrinterTitle"></h2><p>Print on A4 at 100% (actual size) with headers and footers off.</p></div>
      <button type="button" class="primary-button" data-rt-print-now disabled>${icon('tag', 17)} Print / Save PDF</button><button type="button" class="secondary-button" data-rt-print-close>Close</button></header>
      <div class="rt-printer-body"><iframe title="Red tag print preview"></iframe></div>`;
    document.body.append(printer);
    const frame = printer.querySelector('iframe'), print = printer.querySelector('[data-rt-print-now]');
    frame.addEventListener('load', () => { print.disabled = !frame.getAttribute('src'); });
    print.addEventListener('click', () => frame.contentWindow?.print());
    printer.addEventListener('click', event => { if (event.target === printer || event.target.closest('[data-rt-print-close]')) printer.close(); });
    printer.addEventListener('close', () => { frame.removeAttribute('src'); print.disabled = true; });
    return printer;
  }
  function openPrint(href, title) {
    const dialog = printDialog(), url = new URL(href, location.origin);
    url.searchParams.set('embed', '1');
    const day = url.searchParams.get('date');
    dialog.querySelector('#rtPrinterTitle').textContent = title || (day ? `Red tags for ${fmt(day, {weekday: 'short', day: 'numeric', month: 'long', year: 'numeric'})}` : 'Print red tag');
    dialog.querySelector('iframe').src = url.pathname + url.search;
    if (!dialog.open) dialog.showModal();
  }
  document.addEventListener('click', event => {
    const link = event.target.closest('a[href^="/api/red-tags/print"]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const tag = link.closest('.modal-card, #modalBody')?.querySelector('#modalTitle')?.textContent;
    openPrint(link.getAttribute('href'), link.id === 'genbaPrintOne' && tag ? `Print ${tag}` : '');
  });

  return {mount, refresh, stamp};
})();
