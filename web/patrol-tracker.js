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
    return `<article class="pt-item is-${esc(item.status)}">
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
    (view.monthData?.findings || []).forEach(item => (byDay[keyOf(item.created_at)] ||= []).push(item.status));
    const patrols = view.monthData?.patrols_by_day || {};
    const cells = Array.from({length: lead}, () => '<span class="pt-day pt-day-blank" aria-hidden="true"></span>');
    for (let d = 1; d <= days; d++) {
      const key = `${year}-${String(month + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
      const statuses = (byDay[key] || []).sort((a, b) => ['open', 'action_taken', 'resolved'].indexOf(a) - ['open', 'action_taken', 'resolved'].indexOf(b));
      const open = statuses.filter(s => s !== 'resolved').length, count = patrols[key] || 0;
      const summary = !count ? 'no patrol' : statuses.length ? `${statuses.length} NOT OK, ${open} still open` : 'patrolled, all OK';
      const ticks = statuses.length ? `<span class="pt-ticks">${statuses.slice(0, 8).map(s => `<i class="is-${s}"></i>`).join('')}${statuses.length > 8 ? `<b>+${statuses.length - 8}</b>` : ''}</span>`
        : count ? `<span class="pt-allok">${icon('check', 13)}</span>` : '';
      const classes = ['pt-day', open ? 'has-open' : '', key === today ? 'is-today' : '', key > today ? 'is-future' : ''].filter(Boolean).join(' ');
      cells.push(`<button type="button" class="${classes}" data-pt-day="${key}" aria-pressed="${view.day === key}" aria-label="${esc(fmt(key, {day: 'numeric', month: 'long'}))}: ${summary}" ${key > today ? 'disabled' : ''}><span class="pt-day-num">${d}</span>${ticks}</button>`);
    }
    const title = first.toLocaleDateString('en-MY', {month: 'long', year: 'numeric', timeZone: 'UTC'});
    const atNow = view.month.year === monthStart(new Date()).year && view.month.month === monthStart(new Date()).month;
    return `<div class="pt-cal"><div class="pt-cal-head"><button type="button" data-pt-month="-1" aria-label="Previous month">${icon('chevron', 18)}</button><h3 aria-live="polite">${esc(title)}</h3><button type="button" data-pt-month="1" aria-label="Next month" ${atNow ? 'disabled' : ''}>${icon('chevron', 18)}</button></div>
      <div class="pt-cal-grid">${['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map(d => `<abbr class="pt-weekday" title="${d}">${d[0]}</abbr>`).join('')}${cells.join('')}</div>
      <ul class="pt-legend"><li><i class="is-open"></i>Open</li><li><i class="is-action_taken"></i>In progress</li><li><i class="is-resolved"></i>Closed</li><li>${icon('check', 12)}All OK</li></ul></div>`;
  }

  function list() {
    if (view.day) {
      const items = (view.monthData?.findings || []).filter(item => keyOf(item.created_at) === view.day).sort((a, b) => a.created_at - b.created_at || a.patrol_id - b.patrol_id);
      const patrolled = view.monthData?.patrols_by_day?.[view.day] || 0;
      const open = items.filter(item => item.status !== 'resolved').length;
      const note = !patrolled ? 'No patrol was recorded on this day.' : items.length ? `${items.length} NOT OK ${items.length === 1 ? 'item' : 'items'}, ${open ? `${open} still open` : 'all closed'}` : `${patrolled} ${patrolled === 1 ? 'patrol' : 'patrols'}, every item OK`;
      return `<div class="pt-list-head"><div><h3>${esc(fmt(view.day, {weekday: 'long', day: 'numeric', month: 'long'}))}</h3><p>${note}</p></div><button type="button" class="secondary-button" data-pt-day="">Show all open items</button></div>${items.length ? groups(items) : ''}`;
    }
    const items = (view.openData?.findings || []).slice().sort((a, b) => a.created_at - b.created_at || a.patrol_id - b.patrol_id);
    const waiting = items.filter(item => item.status === 'action_taken').length;
    const note = items.length ? `${items.length} ${items.length === 1 ? 'item' : 'items'} across all dates, oldest first${waiting ? `. ${waiting} waiting for SHE to verify` : ''}` : 'Every NOT OK item is closed. Pick a day to look back.';
    return `<div class="pt-list-head"><div><h3>Needs follow-up</h3><p>${note}</p></div></div>${items.length ? groups(items) : `<div class="pt-empty">${icon('check', 26)}<strong>All caught up</strong></div>`}`;
  }

  function draw() {
    if (!view.root?.isConnected) return;
    const scroll = view.root.querySelector('.pt-list')?.scrollTop || 0;
    view.root.innerHTML = `<div class="pt">${calendar()}<div class="pt-list" aria-live="polite">${list()}</div></div>${view.error ? `<p class="form-error" role="alert">${esc(view.error)}</p>` : ''}`;
    view.root.querySelector('.pt-list').scrollTop = scroll;
  }

  async function load(force = false) {
    if (!view.root?.isConnected || view.busy) return;
    view.busy = true;
    try {
      const {start, end} = monthRange(view.month);
      const [monthData, openData] = await Promise.all([api(`/api/patrols/findings?start=${start}&end=${end}`), api('/api/patrols/findings?open=1')]);
      const snapshot = JSON.stringify([view.month, monthData, openData]);
      view.error = '';
      if (!force && snapshot === view.snapshot) return;
      Object.assign(view, {monthData, openData, snapshot});
      draw();
    } catch (error) { view.error = error.message; draw(); }
    finally { view.busy = false; }
  }

  function mount(root) {
    const fresh = view.root !== root;
    view.root = root;
    if (fresh || !view.month) { view.month = monthStart(new Date()); view.day = null; view.snapshot = ''; root.innerHTML = SHEUI.skeleton('list', 3, 'Loading findings'); }
    if (root.dataset.ptBound) return load();
    root.dataset.ptBound = 'true';
    root.addEventListener('click', event => {
      const step = event.target.closest('[data-pt-month]');
      if (step) {
        const date = new Date(Date.UTC(view.month.year, view.month.month + Number(step.dataset.ptMonth), 1));
        view.month = {year: date.getUTCFullYear(), month: date.getUTCMonth()}; view.day = null; view.monthData = null;
        draw(); load(true); return;
      }
      const day = event.target.closest('[data-pt-day]');
      if (day) { view.day = day.dataset.ptDay && view.day !== day.dataset.ptDay ? day.dataset.ptDay : null; draw(); root.querySelector('.pt-list-head')?.scrollIntoView({block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'}); }
    });
    return load();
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

  async function save(event) {
    event.preventDefault();
    const form = event.target, button = form.querySelector('[type=submit]'), error = form.querySelector('#ptError');
    const message = form.querySelector('#ptMessage').value.trim(), files = [...form.querySelector('#ptPhotos').files];
    const status = form.querySelector('input[name=ptStatus]:checked')?.value || form.dataset.status;
    const id = form.dataset.patrolId, key = form.dataset.itemKey;
    error.hidden = true; button.disabled = true; button.textContent = 'Saving…';
    try {
      validatePatrolFiles(files);
      if (files.some(file => !/\.(jpe?g|png|gif|webp|heic)$/i.test(file.name))) throw new Error('Choose photos for the fix.');
      if (!message && !files.length && status === form.dataset.status) throw new Error('Write what was done, add a photo or change the status.');
      if (!form.dataset.updateId) {
        const result = await api(`/api/patrols/${id}/updates`, 'POST', {item_key: key, status, expected_status: form.dataset.status,
          message: message || (files.length ? 'Added fix photos.' : `Status changed to ${label(status)}.`)});
        form.dataset.updateId = result.id; form.dataset.uploaded = '0';
      }
      await uploadPatrolFiles(id, files.slice(Number(form.dataset.uploaded)), '', form.dataset.updateId, () => {
        form.dataset.uploaded = String(Number(form.dataset.uploaded) + 1); button.textContent = `Uploading ${form.dataset.uploaded} of ${files.length}…`;
      });
      notify(status === 'resolved' && form.dataset.status !== 'resolved' ? 'Item closed.' : 'Follow-up saved.');
      await open(id, key, opener);
      afterSave(id);
    } catch (err) {
      error.textContent = form.dataset.updateId ? `Follow-up saved, but a photo did not upload. ${err.message} Save again to retry the photos.` : err.message;
      error.hidden = false; button.disabled = false; button.textContent = form.dataset.updateId ? 'Retry photo upload' : 'Save follow-up';
    }
  }

  function afterSave(id) {
    if (view.root?.isConnected) load(true);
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
