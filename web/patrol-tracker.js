/* Patrol tracking, one NOT OK item at a time.
   PatrolTracker.mount(el) draws a month calendar of patrol days next to the follow-up list;
   PatrolTracker.rows(items, patrol) draws item rows anywhere; any [data-pt-follow="patrolId:itemKey"]
   button opens the follow-up panel for that single item. */
const PatrolTracker = (() => {
  const TZ = 'Asia/Kuala_Lumpur';
  const esc = value => escapeHtml(String(value ?? ''));
  const dayKey = new Intl.DateTimeFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'});
  const keyOf = seconds => dayKey.format(new Date(seconds * 1000));
  const noon = key => new Date(key + 'T12:00:00+08:00');
  const fmt = (key, options) => noon(key).toLocaleDateString('en-MY', {timeZone: TZ, ...options});
  const when = seconds => new Date(seconds * 1000).toLocaleString('en-MY', {timeZone: TZ, day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  const label = status => patrolStatusLabels[status] || 'Open';
  const canClose = () => ['admin', 'executive'].includes(currentUser?.role);
  const view = {month: null, day: null, monthData: null, openData: null, root: null, busy: false, snapshot: '', error: ''};

  /* "2) Emergency exits are clear | Laluan keluar…" → English line, Malay line */
  function split(text) {
    const [english, malay] = String(text || '').replace(/^\d+\)\s*/, '').split(/\s*\|\s*/);
    return {english: english || 'Checklist item', malay: malay || ''};
  }

  function monthStart(date) {
    const [year, month] = dayKey.format(date).split('-').map(Number);
    return {year, month: month - 1};
  }
  function monthRange({year, month}) {
    const start = Date.UTC(year, month, 1) / 1000 - 8 * 3600;
    const end = Date.UTC(year, month + 1, 1) / 1000 - 8 * 3600;
    return {start, end};
  }

  function photo(url, kind, count) {
    if (!url) return `<span class="pt-photo pt-photo-empty">${kind === 'After' ? 'No fix photo yet' : 'No photo'}</span>`;
    return `<a class="pt-photo" href="${esc(url)}" target="_blank" rel="noopener" aria-label="Open ${kind.toLowerCase()} photo"><img src="${esc(url)}" alt="${kind} photo" loading="lazy">${count > 1 ? `<span>+${count - 1}</span>` : ''}</a>`;
  }

  function row(item) {
    const text = split(item.label);
    return `<article class="pt-item is-${esc(item.status)}" data-pt-card="${esc(item.patrol_id)}:${esc(item.key)}">
      <div class="pt-item-copy"><p class="pt-item-label">${esc(text.english)}</p>${text.malay ? `<p class="pt-item-ms">${esc(text.malay)}</p>` : ''}${item.remark ? `<p class="pt-item-remark">${esc(item.remark)}</p>` : ''}</div>
      <div class="pt-evidence"><figure><figcaption>Before</figcaption>${photo(item.before_url, 'Before', item.before_count)}</figure><figure><figcaption>After</figcaption>${photo(item.after_url, 'After', item.after_count)}</figure></div>
      <div class="pt-item-side"><span class="patrol-status patrol-status-${esc(item.status)}">${label(item.status)}</span><button type="button" class="${item.status === 'resolved' ? 'secondary-button' : 'primary-button'}" data-pt-follow="${esc(item.patrol_id)}:${esc(item.key)}">${item.status === 'resolved' ? 'View' : 'Follow up'}</button></div>
    </article>`;
  }

  /* Rows for one patrol's items, as returned by /api/patrols/:id (detail page). */
  function rows(items, patrol) {
    const url = files => files.length ? `/api/patrols/${patrol.id}/attachments/${files[files.length - 1].id}` : '';
    return items.map(item => row({...item, patrol_id: patrol.id, before_url: item.before.length ? `/api/patrols/${patrol.id}/attachments/${item.before[0].id}` : '',
      before_count: item.before.length, after_url: url(item.after), after_count: item.after.length})).join('');
  }

  function groups(findings) {
    const byPatrol = new Map();
    findings.forEach(item => { if (!byPatrol.has(item.patrol_id)) byPatrol.set(item.patrol_id, []); byPatrol.get(item.patrol_id).push(item); });
    return [...byPatrol.values()].map(items => {
      const first = items[0], closed = items.filter(item => item.status === 'resolved').length;
      return `<section class="pt-group"><header>${view.day ? '' : `<h4>${esc(fmt(keyOf(first.created_at), {weekday: 'short', day: 'numeric', month: 'short'}))}</h4>`}<a href="#/daily-safety-patrol/${esc(first.patrol_id)}">Patrol #${esc(first.patrol_id)}</a><span>${esc(first.inspector)}</span>${view.day ? `<span class="pt-group-progress">${closed} of ${items.length} closed</span>` : ''}</header>${items.map(row).join('')}</section>`;
    }).join('');
  }

  function calendar() {
    const {year, month} = view.month;
    const first = new Date(Date.UTC(year, month, 1));
    const days = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const lead = (first.getUTCDay() + 6) % 7;
    const today = keyOf(Date.now() / 1000);
    const byDay = {};
    (view.monthData?.findings || []).forEach(item => (byDay[keyOf(item.created_at)] ||= []).push(item));
    const patrols = view.monthData?.patrols_by_day || {};
    const cells = Array.from({length: lead}, () => '<span class="pt-day pt-day-blank" aria-hidden="true"></span>');
    for (let d = 1; d <= days; d++) {
      const key = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
      const order = ['open', 'action_taken', 'resolved'], items = (byDay[key] || []).sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)), statuses = items.map(item => item.status);
      const open = statuses.filter(s => s !== 'resolved').length, count = patrols[key] || 0;
      const summary = !count ? 'no patrol' : statuses.length ? `${statuses.length} NOT OK, ${open} still open` : 'patrolled, all OK';
      const ticks = statuses.length ? `<span class="pt-ticks">${items.slice(0, 8).map((item, i) => `<i class="is-${item.status}" data-pt-tick="${esc(item.patrol_id)}:${esc(item.key)}" data-i="${i}"></i>`).join('')}${statuses.length > 8 ? `<b>+${statuses.length - 8}</b>` : ''}</span>`
        : count ? `<span class="pt-allok">${icon('check', 13)}</span>` : '';
      const classes = ['pt-day', open ? 'has-open' : '', key === today ? 'is-today' : '', key > today ? 'is-future' : ''].filter(Boolean).join(' ');
      cells.push(`<button type="button" class="${classes}" data-pt-day="${key}" aria-pressed="${view.day === key}" aria-label="${esc(fmt(key, {day: 'numeric', month: 'long'}))}: ${summary}" ${key > today ? 'disabled' : ''}><span class="pt-day-num">${d}</span>${ticks}</button>`);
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
  function frame() {
    return `<div class="pt"><div class="pt-cal"><div class="pt-cal-head"><button type="button" data-pt-month="-1" aria-label="Previous month">${icon('chevron', 18)}</button><h3 aria-live="polite"></h3><button type="button" data-pt-month="1" aria-label="Next month">${icon('chevron', 18)}</button></div>
      <div class="pt-cal-weekdays">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<abbr class="pt-weekday" title="${d}">${d[0]}</abbr>`).join('')}</div>
      <div class="pt-cal-viewport"><div class="pt-cal-grid"></div></div>
      <ul class="pt-legend"><li><i class="is-open"></i>Open</li><li><i class="is-action_taken"></i>In progress</li><li><i class="is-resolved"></i>Closed</li><li>${icon('check', 12)}All OK</li></ul></div>
      <div class="pt-list" aria-live="polite"></div></div><p class="form-error" role="alert" hidden></p>`;
  }

  function list() {
    if (view.day) {
      const items = (view.monthData?.findings || []).filter(item => keyOf(item.created_at) === view.day).sort((a, b) => a.created_at - b.created_at || a.patrol_id - b.patrol_id);
      const patrolled = view.monthData?.patrols_by_day?.[view.day] || 0;
      const open = items.filter(item => item.status !== 'resolved').length;
      const note = !patrolled ? 'No patrol was recorded on this day.' : items.length ? `${items.length} NOT OK ${items.length === 1 ? 'item' : 'items'}, ${open ? `${open} still open` : 'all closed'}` : `${patrolled} ${patrolled === 1 ? 'patrol' : 'patrols'}, every item OK`;
      return `<div class="pt-list-head"><div><h3>${esc(fmt(view.day, {weekday: 'long', day: 'numeric', month: 'long'}))}</h3><p>${note}</p></div><button type="button" class="secondary-button" data-pt-day="">Show all open items</button></div>${items.length ? groups(items) : ''}`;
    }
    const items = (view.openData?.findings || []).filter(item => item.status !== 'resolved').sort((a, b) => a.created_at - b.created_at || a.patrol_id - b.patrol_id);
    const waiting = items.filter(item => item.status === 'action_taken').length;
    const note = items.length ? `${items.length} ${items.length === 1 ? 'item' : 'items'} across all dates, oldest first${waiting ? `. ${waiting} waiting for SHE to verify` : ''}` : 'Every NOT OK item is closed. Pick a day to look back.';
    return `<div class="pt-list-head"><div><h3>Needs follow-up</h3><p>${note}</p></div></div>${items.length ? groups(items) : `<div class="pt-empty">${icon('check', 26)}<strong>All caught up</strong></div>`}`;
  }

  /* ---------- Drawing: the frame is built once; month grid and list update in place ---------- */
  const EASE = 'cubic-bezier(.65, 0, .35, 1)';
  const moving = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  function ensureFrame() {
    if (!view.root.querySelector(':scope > .pt')) view.root.innerHTML = frame();
  }
  function stamp(tick, i) { tick.style.setProperty('--i', i); }

  /* direction: -1 / 1 slides the new month in from that side; ticks: grow the marks in */
  function drawCalendar({direction = 0, ticks = false} = {}) {
    const title = view.root.querySelector('.pt-cal-head h3'), grid = view.root.querySelector('.pt-cal-grid');
    title.textContent = monthTitle();
    view.root.querySelector('[data-pt-month="1"]').disabled = atCurrentMonth();
    grid.innerHTML = calendar();
    grid.querySelectorAll('[data-i]').forEach(tick => { stamp(tick, tick.getAttribute('data-i')); tick.removeAttribute('data-i'); });
    if (!moving()) return;
    if (direction) {
      grid.animate([{opacity: 0, transform: `translateX(${direction * 32}px)`}, {opacity: 1, transform: 'none'}], {duration: 380, easing: EASE});
      title.animate([{opacity: 0, transform: `translateX(${direction * 14}px)`}, {opacity: 1, transform: 'none'}], {duration: 380, easing: EASE});
    }
    if (ticks) { grid.classList.remove('is-growing'); void grid.offsetWidth; grid.classList.add('is-growing'); setTimeout(() => grid.classList.remove('is-growing'), 900); }
  }

  /* stagger: cards rise in one after another (on navigation, not on background refreshes) */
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
    view.root.querySelectorAll('.pt-day[data-pt-day]').forEach(cell => cell.setAttribute('aria-pressed', String(cell.dataset.ptDay === view.day)));
    drawList(true);
    view.root.querySelector('.pt-list-head')?.scrollIntoView({block: 'nearest', behavior: moving() ? 'smooth' : 'auto'});
  }

  /* first: initial load, stagger everything; month: a month change, grow the new marks */
  async function load({first = false, month = false} = {}) {
    if (!view.root?.isConnected || view.busy) return;
    view.busy = true;
    const asked = JSON.stringify(view.month);
    try {
      const {start, end} = monthRange(view.month);
      const [monthData, openData] = await Promise.all([api(`/api/patrols/findings?start=${start}&end=${end}`), api('/api/patrols/findings?open=1')]);
      // A save in flight owns the screen; the refresh after it reconciles.
      if (!view.root?.isConnected || asked !== JSON.stringify(view.month) || view.pending) return;
      const snapshot = JSON.stringify([view.month, monthData, openData]);
      view.error = '';
      if (snapshot !== view.snapshot) {
        Object.assign(view, {monthData, openData, snapshot});
        ensureFrame();
        drawCalendar({ticks: first || month});
        drawList(first || (month && Boolean(view.day)));
      }
      drawError();
    } catch (error) { view.error = error.message; if (view.root.querySelector('.pt')) drawError(); else view.root.innerHTML = `<p class="form-error" role="alert">${esc(error.message)}</p>`; }
    finally { view.busy = false; if (view.queued) { view.queued = false; load({month: true}); } }
  }

  function mount(root) {
    const fresh = view.root !== root;
    view.root = root;
    if (fresh || !view.month) { view.month = monthStart(new Date()); view.day = null; view.snapshot = ''; root.innerHTML = SHEUI.skeleton('list', 3, 'Loading findings'); }
    if (root.dataset.ptBound) return load({first: fresh});
    root.dataset.ptBound = 'true';
    root.addEventListener('click', event => {
      const step = event.target.closest('[data-pt-month]');
      if (step) {
        const direction = Number(step.dataset.ptMonth);
        const date = new Date(Date.UTC(view.month.year, view.month.month + direction, 1));
        const hadDay = Boolean(view.day);
        view.month = {year: date.getUTCFullYear(), month: date.getUTCMonth()}; view.day = null; view.monthData = null; view.snapshot = '';
        drawCalendar({direction});
        if (hadDay) drawList(true);
        if (view.busy) view.queued = true; else load({month: true});
        return;
      }
      const day = event.target.closest('[data-pt-day]');
      if (day) selectDay(day.dataset.ptDay);
    });
    return load({first: true});
  }

  /* ---------- Optimistic follow-up: the card, its calendar mark and counts change at once ---------- */
  function setStatus(patrolId, key, status) {
    const id = `${patrolId}:${key}`;
    const patch = data => data && {...data, findings: data.findings.map(f => `${f.patrol_id}:${f.key}` === id ? {...f, status} : f)};
    view.monthData = patch(view.monthData); view.openData = patch(view.openData);
    document.querySelectorAll(`[data-pt-card="${CSS.escape(id)}"]`).forEach(card => {
      const leaving = status === 'resolved' && card.closest('[data-patrol-tracker]') && !view.day;
      card.className = `pt-item is-${status}`;
      const pill = card.querySelector('.patrol-status'); pill.className = `patrol-status patrol-status-${status}`; pill.textContent = label(status);
      const button = card.querySelector('[data-pt-follow]'); button.className = status === 'resolved' ? 'secondary-button' : 'primary-button'; button.textContent = status === 'resolved' ? 'View' : 'Follow up';
      if (leaving) collapse(card);
    });
    document.querySelectorAll(`[data-pt-tick="${CSS.escape(id)}"]`).forEach(tick => { tick.className = `is-${status}`; });
    if (view.root?.isConnected && view.monthData) {
      view.root.querySelectorAll('.pt-day[data-pt-day]').forEach(cell => {
        const open = view.monthData.findings.some(f => keyOf(f.created_at) === cell.dataset.ptDay && f.status !== 'resolved');
        cell.classList.toggle('has-open', open);
      });
      const head = view.root.querySelector('.pt-list-head p');
      if (head && !view.day) {
        const items = view.openData.findings.filter(f => f.status !== 'resolved'), waiting = items.filter(f => f.status === 'action_taken').length;
        head.textContent = items.length ? `${items.length} ${items.length === 1 ? 'item' : 'items'} across all dates, oldest first${waiting ? `. ${waiting} waiting for SHE to verify` : ''}` : 'Every NOT OK item is closed. Pick a day to look back.';
      }
    }
  }
  function collapse(card) {
    if (!moving()) { card.remove(); return; }
    const height = card.offsetHeight;
    card.animate([{opacity: 1, transform: 'none', height: height + 'px', marginBottom: '8px'}, {opacity: 0, transform: 'scale(.98)', height: '0px', marginBottom: '0px', paddingTop: '0px', paddingBottom: '0px'}],
      {duration: 420, delay: 500, easing: EASE, fill: 'forwards'}).finished.then(() => {
      const group = card.closest('.pt-group'); card.remove();
      if (group && !group.querySelector('.pt-item')) group.remove();
    }).catch(() => {});
  }

  /* ---------- Follow-up panel for one item ---------- */
  let sheet = null, opener = null;
  function sheetElement() {
    if (sheet) return sheet;
    sheet = document.createElement('dialog');
    sheet.className = 'pt-sheet';
    sheet.setAttribute('aria-labelledby', 'ptSheetTitle');
    document.body.append(sheet);
    sheet.addEventListener('click', event => { if (event.target === sheet || event.target.closest('[data-pt-close]')) sheet.close(); });
    sheet.addEventListener('close', () => { sheet.innerHTML = ''; opener?.focus?.(); opener = null; });
    sheet.addEventListener('submit', save);
    sheet.addEventListener('change', event => {
      if (event.target.id !== 'ptPhotos') return;
      sheet.querySelector('#ptPhotoNames').textContent = [...event.target.files].map(file => file.name).join(', ');
    });
    return sheet;
  }

  function gallery(patrolId, files, empty) {
    return files.length ? `<div class="pt-gallery">${files.map(file => `<a href="/api/patrols/${patrolId}/attachments/${file.id}" target="_blank" rel="noopener"><img src="/api/patrols/${patrolId}/attachments/${file.id}" alt="${esc(file.filename)}" loading="lazy"></a>`).join('')}</div>` : `<p class="pt-muted">${empty}</p>`;
  }

  function sheetMarkup(patrol, item) {
    const text = split(item.label);
    const history = (patrol.updates || []).filter(update => update.item_key === item.key || !update.item_key);
    const choices = Object.entries(patrolStatusLabels).filter(([value]) => value !== 'resolved' || canClose() || item.status === 'resolved');
    const date = new Date(patrol.created_at * 1000).toLocaleDateString('en-MY', {timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short', year: 'numeric'});
    return `<div class="pt-sheet-inner">
      <header class="pt-sheet-head"><span class="patrol-status patrol-status-${esc(item.status)}">${label(item.status)}</span><button type="button" class="pt-sheet-close" data-pt-close aria-label="Close follow-up">×</button></header>
      <h2 id="ptSheetTitle" tabindex="-1">${esc(text.english)}</h2>${text.malay ? `<p class="pt-item-ms">${esc(text.malay)}</p>` : ''}
      <p class="pt-sheet-meta">${esc(date)}, ${esc(patrol.inspector_name)}. <a href="#/daily-safety-patrol/${patrol.id}" data-pt-close>Patrol #${patrol.id}</a></p>
      ${item.remark ? `<blockquote class="pt-sheet-remark">${esc(item.remark)}</blockquote>` : ''}
      <div class="pt-sheet-evidence"><section><h3>Before</h3>${gallery(patrol.id, item.before, 'No photo taken at inspection.')}</section><section><h3>After</h3>${gallery(patrol.id, item.after, 'No fix photo yet.')}</section></div>
      <section class="pt-sheet-history"><h3>Follow-up so far</h3>${history.length ? `<ol>${history.map(update => `<li class="is-${esc(update.status)}"><div><strong>${esc(update.author)}</strong><span class="patrol-status patrol-status-${esc(update.status)}">${label(update.status)}</span></div><small>${esc(when(update.created_at))}${update.item_key ? '' : ', for the whole patrol'}</small><p>${esc(update.message)}</p>${update.attachments.length ? gallery(patrol.id, update.attachments, '') : ''}</li>`).join('')}</ol>` : '<p class="pt-muted">Nothing yet. Add the first action below.</p>'}</section>
      <form class="pt-sheet-form" data-patrol-id="${patrol.id}" data-item-key="${esc(item.key)}" data-status="${esc(item.status)}">
        <label for="ptMessage">What was done?</label>
        <textarea id="ptMessage" rows="3" maxlength="2000" placeholder="For example: Moved the pallet away from the exit door."></textarea>
        <label class="pt-photo-pick" for="ptPhotos">${icon('camera', 18)}<span>Add fix photos</span><small id="ptPhotoNames">Up to 10</small></label>
        <input id="ptPhotos" type="file" accept=".jpg,.jpeg,.png,.gif,.webp,.heic" multiple>
        <fieldset><legend>Status of this item</legend><div class="pt-choice">${choices.map(([value, text]) => `<label><input type="radio" name="ptStatus" value="${value}" ${value === item.status ? 'checked' : ''}><span>${text}</span></label>`).join('')}</div>
        <small class="pt-muted">${canClose() ? 'Close the item once you have checked the fix.' : 'Choose In progress when the fix is ready for SHE to check.'}</small></fieldset>
        <p class="form-error" id="ptError" role="alert" hidden></p>
        <button type="submit" class="primary-button">Save follow-up</button>
      </form></div>`;
  }

  async function open(patrolId, key, source) {
    const dialog = sheetElement();
    opener = source || document.activeElement;
    dialog.innerHTML = `<div class="pt-sheet-inner">${SHEUI.skeleton('list', 3, 'Loading finding')}</div>`;
    if (!dialog.open) dialog.showModal();
    try {
      const {patrol} = await api(`/api/patrols/${patrolId}`);
      const item = (patrol.items || []).find(entry => entry.key === key);
      if (!item) throw new Error('This item is no longer marked NOT OK.');
      if (!dialog.open) return;
      dialog.innerHTML = sheetMarkup(patrol, item);
      dialog.querySelector('#ptSheetTitle').focus?.();
    } catch (error) {
      dialog.innerHTML = `<div class="pt-sheet-inner"><header class="pt-sheet-head"><span></span><button type="button" class="pt-sheet-close" data-pt-close aria-label="Close">×</button></header><p class="form-error">${esc(error.message)}</p></div>`;
    }
  }

  /* The sheet shows the new status and a pending history entry straight away; the server
     reply then replaces it. A refused save puts everything back and explains why. */
  function optimisticSheet(form, status, message, files) {
    const pill = sheet.querySelector('.pt-sheet-head .patrol-status');
    const before = {pillClass: pill.className, pillText: pill.textContent};
    pill.className = `patrol-status patrol-status-${status}`; pill.textContent = label(status);
    const history = sheet.querySelector('.pt-sheet-history');
    let list = history.querySelector('ol');
    const empty = history.querySelector('.pt-muted');
    if (!list) { list = document.createElement('ol'); history.append(list); }
    if (empty) empty.hidden = true;
    const entry = document.createElement('li');
    entry.className = `is-${status} is-pending`;
    entry.innerHTML = `<div><strong>${esc(currentUser.display_name)}</strong><span class="patrol-status patrol-status-${esc(status)}">${label(status)}</span></div><small>Saving…${files.length ? ` ${files.length} ${files.length === 1 ? 'photo' : 'photos'} uploading` : ''}</small><p>${esc(message || (files.length ? 'Added fix photos.' : `Status changed to ${label(status)}.`))}</p>`;
    list.append(entry);
    if (moving()) entry.animate([{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}], {duration: 320, easing: EASE});
    entry.scrollIntoView({block: 'nearest', behavior: moving() ? 'smooth' : 'auto'});
    form.querySelector('#ptMessage').value = '';
    return () => { pill.className = before.pillClass; pill.textContent = before.pillText; entry.remove(); if (empty) empty.hidden = false; };
  }

  async function save(event) {
    event.preventDefault();
    const form = event.target, button = form.querySelector('[type=submit]'), error = form.querySelector('#ptError');
    const field = form.querySelector('#ptMessage'), message = field.value.trim(), files = [...form.querySelector('#ptPhotos').files];
    const previous = form.dataset.status;
    const status = form.querySelector('input[name=ptStatus]:checked')?.value || previous;
    const id = form.dataset.patrolId, key = form.dataset.itemKey;
    error.hidden = true;
    try {
      validatePatrolFiles(files);
      if (files.some(file => !/\.(jpe?g|png|gif|webp|heic)$/i.test(file.name))) throw new Error('Choose photos for the fix.');
      if (!message && !files.length && status === previous) throw new Error('Write what was done, add a photo or change the status.');
    } catch (err) { error.textContent = err.message; error.hidden = false; return; }
    button.disabled = true; button.textContent = 'Saving…';
    let undo = null;
    if (!form.dataset.updateId) {
      const data = {monthData: view.monthData, openData: view.openData, snapshot: view.snapshot};
      view.pending = true;
      const undoSheet = optimisticSheet(form, status, message, files);
      setStatus(id, key, status);
      undo = () => {
        undoSheet(); field.value = message;
        Object.assign(view, data);
        if (view.root?.isConnected && view.root.querySelector('.pt')) { drawCalendar(); drawList(); }
        document.querySelectorAll(`[data-pt-card="${CSS.escape(`${id}:${key}`)}"]`).forEach(card => { if (!card.closest('[data-patrol-tracker]')) card.className = `pt-item is-${previous}`; });
      };
    }
    try {
      if (!form.dataset.updateId) {
        const result = await api(`/api/patrols/${id}/updates`, 'POST', {item_key: key, status, expected_status: previous,
          message: message || (files.length ? 'Added fix photos.' : `Status changed to ${label(status)}.`)});
        form.dataset.updateId = result.id; form.dataset.uploaded = '0';
      }
      await uploadPatrolFiles(id, files.slice(Number(form.dataset.uploaded)), '', form.dataset.updateId, () => {
        form.dataset.uploaded = String(Number(form.dataset.uploaded) + 1); button.textContent = `Uploading ${form.dataset.uploaded} of ${files.length}…`;
      });
      notify(status === 'resolved' && previous !== 'resolved' ? 'Item closed.' : 'Follow-up saved.');
      view.pending = false;
      if (sheet.open) await open(id, key, opener);
      afterSave(id);
    } catch (err) {
      view.pending = false;
      if (!form.dataset.updateId && undo) undo();
      error.textContent = form.dataset.updateId ? `Follow-up saved, but a photo did not upload. ${err.message} Save again to retry the photos.` : err.message;
      error.hidden = false; button.disabled = false; button.textContent = form.dataset.updateId ? 'Retry photo upload' : 'Save follow-up';
      if (form.dataset.updateId) afterSave(id);
    }
  }

  function afterSave(id) {
    // Let a closed card finish folding away before the list is refreshed from the server.
    if (view.root?.isConnected) setTimeout(() => load(), moving() ? 1000 : 0);
    if (currentRoute() === 'daily-safety-patrol' && location.hash.split('?')[0].split('/')[2] === String(id)) {
      const y = window.scrollY; renderPatrolDetail(id).then(() => window.scrollTo(0, y));
    }
  }

  document.addEventListener('click', event => {
    const button = event.target.closest('[data-pt-follow]');
    if (!button) return;
    event.preventDefault();
    const [patrolId, ...key] = button.dataset.ptFollow.split(':');
    open(patrolId, key.join(':'), button);
  });

  return {mount, refresh: () => load(), rows, open, split};
})();
