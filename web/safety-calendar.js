/* Safety Calendar: the SHE whiteboard month (Mon–Sun) with the activity sheet's details for each day.
   Executives and Admins add, edit, delete and tick events Done; changes show at once and roll back
   if the server refuses. Users view. Public holidays (national + Selangor) come from the server's
   holiday feed; manual "Public holiday" events cover the days it misses. */
const SafetyCalendar = (() => {
  const TZ = 'Asia/Kuala_Lumpur';
  const EASE = 'cubic-bezier(.65, 0, .35, 1)';
  const CATEGORIES = {
    gemba: 'Gemba', training: 'Training', monitoring: 'Monitoring & testing',
    meeting: 'Meeting', audit: 'Audit', other: 'Other', holiday: 'Public holiday'
  };
  const esc = value => escapeHtml(String(value ?? ''));
  const moving = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  const todayKey = () => new Intl.DateTimeFormat('en-CA', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
  const utc = key => new Date(key + 'T00:00:00Z');
  const keyOf = d => d.toISOString().slice(0, 10);
  const addDays = (key, n) => { const d = utc(key); d.setUTCDate(d.getUTCDate() + n); return keyOf(d); };
  const shiftMonth = (month, by) => { const [y, m] = month.split('-').map(Number); return new Date(Date.UTC(y, m - 1 + by, 1)).toISOString().slice(0, 7); };
  const monthName = month => utc(month + '-01').toLocaleDateString('en-MY', {month: 'long', year: 'numeric', timeZone: 'UTC'});
  const longDay = key => utc(key).toLocaleDateString('en-MY', {weekday: 'long', day: 'numeric', month: 'long', timeZone: 'UTC'});
  const weekday = key => (utc(key).getUTCDay() + 6) % 7; // Monday 0 … Sunday 6
  const clock = value => {
    if (!value) return '';
    const [h, m] = value.split(':').map(Number), suffix = h < 12 ? 'am' : 'pm', hour = h % 12 || 12;
    return m ? `${hour}:${String(m).padStart(2, '0')}${suffix}` : `${hour}${suffix}`;
  };
  const when = e => e.all_day || !e.start_time ? 'All day' : clock(e.start_time) + (e.end_time ? '–' + clock(e.end_time) : '');
  /* Gemba walks that belong to another module link straight to it. */
  const moduleLink = e => e.category !== 'gemba' ? null
    : /red ?tag/i.test(e.title) ? ['#/red-tag-home', 'Open Red Tag']
    : /air ?leak/i.test(e.title) ? ['#/air-leak-home', 'Open Air Leak'] : null;
  const EXPAND = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/></svg>';
  const SHRINK = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/></svg>';

  const state = {month: null, selected: null, data: null, timer: 0, direction: 0, seq: 0, local: 0};
  let root = null;

  /* ---------- Data ---------- */
  function range(month) {
    const first = month + '-01', start = addDays(first, -weekday(first));
    const last = addDays(shiftMonth(month, 1) + '-01', -1), end = addDays(last, 6 - weekday(last));
    return [start, end];
  }
  const events = () => state.data?.events || [];
  const eventsOn = key => events().filter(e => e.date === key);
  const sortEvents = list => list.sort((a, b) => a.date.localeCompare(b.date)
    || (b.category === 'holiday') - (a.category === 'holiday')
    || (b.all_day || !b.start_time) - (a.all_day || !a.start_time)
    || String(a.start_time || '').localeCompare(String(b.start_time || '')) || a.id - b.id);
  const holidaysOn = key => (state.data?.holidays || []).filter(h => h.date === key);
  const isHoliday = key => holidaysOn(key).some(h => !h.hidden) || eventsOn(key).some(e => e.category === 'holiday');
  const canEdit = () => Boolean(state.data?.can_edit);
  const canAddPeople = () => Boolean(state.data?.can_add_people);
  const mine = e => (e.people || []).some(p => p.id === currentUser?.id);

  async function load({quiet = false} = {}) {
    const asked = state.month, seq = ++state.seq, local = state.local, [from, to] = range(asked);
    try {
      const data = await api(`/api/safety-calendar?from=${from}&to=${to}`);
      // A newer request, another month or an edit made meanwhile wins over this answer.
      if (!root?.isConnected || seq !== state.seq || asked !== state.month || local !== state.local) return;
      if (quiet && JSON.stringify(data) === JSON.stringify(state.data)) return;
      state.data = data;
      draw({animated: !quiet});
      root.querySelector('[data-cal-error]').hidden = true;
    } catch (error) {
      if (!root?.isConnected || seq !== state.seq) return;
      const box = root.querySelector('[data-cal-error]'); box.textContent = error.message; box.hidden = false;
      SHEUI.settle(root);
    }
  }

  /* Instant update with rollback: apply locally, send, and restore the copy if the server refuses. */
  async function optimistic(apply, commit, done) {
    const before = JSON.parse(JSON.stringify(state.data));
    state.local++;
    apply(); draw({animated: false});
    try {
      const result = await commit();
      done?.(result);
      draw({animated: false});
      return result;
    } catch (error) {
      state.data = before; state.local++;
      draw({animated: false});
      notify(error.message);
      throw error;
    }
  }

  /* ---------- Month grid ---------- */
  function chip(e) {
    const time = e.all_day || !e.start_time ? '' : `<span class="cal-chip-time">${esc(clock(e.start_time))}</span>`;
    return `<button type="button" class="cal-chip is-${e.category}${e.done ? ' is-done' : ''}${mine(e) ? ' is-mine' : ''}" data-chip="${e.id}" title="${esc(when(e) + ' ' + e.title + (e.done ? ' (Done)' : '') + (mine(e) ? ' (you are in this)' : ''))}">${time}<span class="cal-chip-title">${esc(e.title)}</span></button>`;
  }
  function cell(key) {
    const now = state.data.today, inMonth = key.startsWith(state.month), list = eventsOn(key);
    const ph = holidaysOn(key).filter(h => !h.hidden), manual = list.filter(e => e.category === 'holiday');
    const items = list.filter(e => e.category !== 'holiday'), room = 3, extra = items.length - room;
    const names = [...ph.map(h => h.name), ...manual.map(e => e.title)];
    const classes = ['cal-day', inMonth ? '' : 'is-outside', weekday(key) > 4 ? 'is-weekend' : '', names.length ? 'is-holiday' : '',
      key === now ? 'is-today' : '', key === state.selected ? 'is-selected' : '', key < now ? 'is-past' : ''].filter(Boolean).join(' ');
    const label = `${longDay(key)}${names.length ? ', public holiday' : ''}, ${items.length ? items.length + ' event' + (items.length === 1 ? '' : 's') : 'no events'}`;
    return `<div class="${classes}" role="gridcell" data-day="${key}">
      <button type="button" class="cal-num" data-pick="${key}" aria-label="${esc(label)}" aria-pressed="${key === state.selected}">${Number(key.slice(8))}</button>
      ${names.length ? `<span class="cal-ph" title="${esc(names.join(', '))}">PH<span class="cal-ph-name"> ${esc(names[0])}</span></span>` : ''}
      ${canEdit() ? `<button type="button" class="cal-add" data-add="${key}" aria-label="Add an event on ${esc(longDay(key))}">${icon('plus', 14)}</button>` : ''}
      <div class="cal-chips">${items.slice(0, extra > 0 ? room - 1 : room).map(chip).join('')}${extra > 0 ? `<button type="button" class="cal-more" data-pick="${key}">+${extra + 1} more</button>` : ''}</div>
    </div>`;
  }
  function grid() {
    const [start, end] = range(state.month), days = [];
    for (let key = start; key <= end; key = addDays(key, 1)) days.push(key);
    const heads = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    return `<div class="cal-grid" role="grid" aria-label="${esc(monthName(state.month))}">
      <div class="cal-head" role="row">${heads.map((d, i) => `<span role="columnheader" class="${i > 4 ? 'is-weekend' : ''}"><b>${d}</b><i aria-hidden="true">${d[0]}</i></span>`).join('')}</div>
      ${Array.from({length: days.length / 7}, (_, w) => `<div class="cal-week" role="row">${days.slice(w * 7, w * 7 + 7).map(cell).join('')}</div>`).join('')}
    </div>`;
  }

  /* ---------- Selected day ---------- */
  function detail(label, value) { return value ? `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>` : ''; }
  function card(e) {
    const link = moduleLink(e), edit = canEdit();
    return `<article class="cal-event is-${e.category}${e.done ? ' is-done' : ''}" data-event="${e.id}">
      <header>
        <span class="cal-event-when">${esc(when(e))}</span>
        <span class="cal-event-kind">${esc(CATEGORIES[e.category])}${e.series_id ? ' <span title="Repeats weekly">· weekly</span>' : ''}</span>
      </header>
      <h3>${esc(e.title)}</h3>
      ${mine(e) ? '<p class="cal-mine-tag">You’re in this</p>' : ''}
      <dl>${detail('Section', e.section)}${detail('Participants', e.participants)}${detail(e.category === 'monitoring' ? 'Consultant' : 'Trainer / consultant', e.trainer)}${detail('Notes', e.notes)}</dl>
      ${(e.people || []).length || canAddPeople() ? `<div class="cal-people"><span class="cal-people-label">People</span>
        <span class="cal-people-list">${(e.people || []).length ? e.people.map(p => `<span class="cal-person${p.id === currentUser?.id ? ' is-me' : ''}">${esc(p.name)}</span>`).join('') : '<span class="cal-people-none">No one added yet</span>'}</span>
        ${canAddPeople() && e.id > 0 ? `<button type="button" class="cal-text-button" data-people="${e.id}">${(e.people || []).length ? 'Change people' : 'Add people'}</button>` : ''}</div>` : ''}
      <footer>
        ${edit ? `<label class="cal-done"><input type="checkbox" data-done="${e.id}" ${e.done ? 'checked' : ''}><span>Done</span></label>`
               : e.done ? '<span class="cal-done-badge">Done</span>' : ''}
        ${link ? `<a class="cal-link" href="${link[0]}">${esc(link[1])}</a>` : ''}
        ${edit ? `<span class="cal-event-actions"><button type="button" class="secondary-button" data-edit="${e.id}">Edit</button><button type="button" class="cal-delete" data-delete="${e.id}" aria-label="Delete ${esc(e.title)}">Delete</button></span>` : ''}
      </footer>
    </article>`;
  }
  function holidayRow(h) {
    return `<div class="cal-holiday${h.hidden ? ' is-hidden' : ''}"><span><strong>${esc(h.name)}</strong>${h.hidden ? 'Not observed at the factory' : 'Public holiday, Selangor'}</span>
      ${canEdit() ? `<button type="button" class="cal-text-button" data-holiday="${esc(h.date)}" data-holiday-name="${esc(h.name)}" data-hidden="${h.hidden ? 1 : 0}">${h.hidden ? 'Show again' : 'Not observed'}</button>` : ''}</div>`;
  }
  function manualHoliday(e) {
    return `<div class="cal-holiday" data-event="${e.id}"><span><strong>${esc(e.title)}</strong>Public holiday, added by SHE</span>
      ${canEdit() ? `<span class="cal-event-actions"><button type="button" class="cal-text-button" data-edit="${e.id}">Edit</button><button type="button" class="cal-text-button" data-delete="${e.id}">Delete</button></span>` : ''}</div>`;
  }
  function panel() {
    const key = state.selected, list = eventsOn(key), items = list.filter(e => e.category !== 'holiday');
    const weekend = weekday(key) > 4, holiday = isHoliday(key);
    const note = items.length && (weekend || holiday) ? '<p class="cal-quiet-note">No morning alert on weekends and public holidays.</p>' : '';
    return `<header class="cal-panel-head"><div><h2>${esc(longDay(key))}</h2>${key === state.data.today ? '<span class="cal-today-tag">Today</span>' : ''}</div>
        ${canEdit() ? `<button type="button" class="primary-button" data-add="${key}">${icon('plus', 16)} Add event</button>` : ''}</header>
      ${holidaysOn(key).map(holidayRow).join('')}${list.filter(e => e.category === 'holiday').map(manualHoliday).join('')}
      ${items.length ? `<div class="cal-events">${items.map(card).join('')}</div>${note}`
        : `<p class="cal-empty">${holiday || weekend ? 'Nothing scheduled.' : 'Nothing scheduled for this day.'}${canEdit() ? ' Add an event to put it on the board.' : ''}</p>`}`;
  }

  /* ---------- Draw ---------- */
  function draw({animated = true} = {}) {
    if (!root?.isConnected || !state.data) return;
    root.querySelector('[data-cal-title]').textContent = monthName(state.month);
    const sheet = root.querySelector('[data-cal-sheet]');
    sheet.removeAttribute('aria-busy');
    sheet.innerHTML = grid();
    root.querySelector('[data-cal-panel]').innerHTML = panel();
    root.querySelector('[data-cal-today]').hidden = state.selected === state.data.today && state.month === state.data.today.slice(0, 7);
    if (animated && state.direction && moving()) sheet.animate([{opacity: 0, transform: `translateX(${state.direction * 28}px)`}, {opacity: 1, transform: 'none'}], {duration: 380, easing: EASE});
    state.direction = 0;
  }
  function select(key, {scroll = false} = {}) {
    const month = key.slice(0, 7);
    state.selected = key;
    if (month !== state.month) { state.direction = month > state.month ? 1 : -1; state.month = month; draw(); load(); }
    else {
      root.querySelectorAll('.cal-day').forEach(el => {
        const on = el.dataset.day === key;
        el.classList.toggle('is-selected', on);
        el.querySelector('.cal-num').setAttribute('aria-pressed', String(on));
      });
      root.querySelector('[data-cal-panel]').innerHTML = panel();
      root.querySelector('[data-cal-today]').hidden = key === state.data?.today;
    }
    const box = root.querySelector('[data-cal-panel]');
    if (moving()) box.animate([{opacity: .35}, {opacity: 1}], {duration: 220, easing: EASE});
    if (scroll && matchMedia('(max-width: 1099px)').matches) box.scrollIntoView({block: 'start', behavior: moving() ? 'smooth' : 'auto'});
  }

  /* ---------- Changes ---------- */
  const find = id => events().find(e => e.id === Number(id));
  function toggleDone(id, done) {
    const e = find(id);
    if (!e) return;
    optimistic(() => { e.done = done; }, () => api(`/api/safety-calendar/events/${e.id}`, 'PATCH', {done}),
      result => Object.assign(find(e.id) || {}, result.event)).then(() => notify(done ? 'Marked done.' : 'Marked not done.')).catch(() => {});
  }
  function removeEvent(id) {
    const e = find(id);
    if (!e) return;
    const run = scope => {
      const gone = scope === 'following' ? events().filter(x => x.series_id === e.series_id && x.date >= e.date).map(x => x.id) : [e.id];
      dismissModal();
      optimistic(() => { state.data.events = events().filter(x => !gone.includes(x.id)); },
        () => api(`/api/safety-calendar/events/${e.id}`, 'DELETE', {scope}),
        result => { state.data.events = events().filter(x => !result.deleted.includes(x.id)); })
        .then(() => notify(gone.length > 1 ? `${gone.length} events deleted.` : 'Event deleted.')).catch(() => {});
    };
    modalBody.innerHTML = `<h2 id="modalTitle">Delete ${esc(e.title)}?</h2>
      <p class="modal-description">${esc(longDay(e.date))}. ${e.series_id ? 'This event repeats weekly.' : 'This cannot be undone.'}</p>
      <div class="modal-actions cal-delete-actions"><button type="button" class="secondary-button" data-cancel>Cancel</button>
      ${e.series_id ? '<button type="button" class="secondary-button cal-danger" data-scope="following">This and following</button>' : ''}
      <button type="button" class="primary-button cal-danger" data-scope="one">${e.series_id ? 'Only this one' : 'Delete event'}</button></div>`;
    modalBackdrop.hidden = false;
    modalBody.querySelector('[data-cancel]').onclick = closeModal;
    modalBody.querySelectorAll('[data-scope]').forEach(b => b.onclick = () => run(b.dataset.scope));
    modalBody.querySelector('[data-scope="one"]').focus();
  }
  function hideHoliday(date, name, hidden) {
    const h = state.data.holidays.find(x => x.date === date && x.name === name);
    if (!h) return;
    optimistic(() => { h.hidden = hidden; }, () => api(`/api/safety-calendar/holidays/${date}`, 'PATCH', {name, hidden}))
      .then(() => notify(hidden ? `${name} is no longer treated as a holiday.` : `${name} is a holiday again.`)).catch(() => {});
  }

  function form(e = null, date = state.selected) {
    const v = e || {date, title: '', category: 'gemba', all_day: false, start_time: '', end_time: '', section: '', participants: '', trainer: '', notes: '', done: false};
    const timed = !(v.all_day || v.category === 'holiday');
    const field = (name, label, value, attrs = '') => `<label>${label}<input name="${name}" value="${esc(value || '')}" ${attrs}></label>`;
    modalBody.innerHTML = `<h2 id="modalTitle">${e ? 'Edit event' : 'Add an event'}</h2>
      <form class="stacked-form cal-form" id="calendarForm" novalidate>
        ${field('title', 'Event', v.title, 'maxlength="120" required placeholder="e.g. Air Leak Gemba"')}
        <div class="cal-form-row"><label>Category<select name="category">${Object.entries(CATEGORIES).map(([key, label]) => `<option value="${key}" ${key === v.category ? 'selected' : ''}>${label}</option>`).join('')}</select></label>
        ${field('date', 'Date', v.date, 'type="date" required')}</div>
        <div class="cal-form-time" data-time>
          <label class="cal-check"><input type="checkbox" name="all_day" ${timed ? '' : 'checked'}> All day</label>
          <div class="cal-form-row" data-clock ${timed ? '' : 'hidden'}>${field('start_time', 'Starts', v.start_time, 'type="time"')}${field('end_time', 'Ends <small>optional</small>', v.end_time, 'type="time"')}</div>
        </div>
        <div data-details>
          ${field('section', 'Section or location', v.section, 'maxlength="200" placeholder="e.g. FG, Mold Storage, MF"')}
          ${field('participants', 'Participants', v.participants, 'maxlength="200" placeholder="e.g. All Staff"')}
          ${field('trainer', 'Trainer or consultant', v.trainer, 'maxlength="200" placeholder="e.g. Envichem Eng. S/B"')}
        </div>
        <label>Notes<textarea name="notes" maxlength="1000" rows="2">${esc(v.notes)}</textarea></label>
        ${e ? `<label class="cal-check" data-done-field><input type="checkbox" name="done" ${v.done ? 'checked' : ''}> Done</label>`
            : `<label class="cal-check" data-repeat-field><input type="checkbox" name="repeat"> Repeat every week</label>
               <label data-repeat-until hidden>Until<input type="date" name="repeat_until"></label>`}
        <p class="field-hint" data-cal-warning hidden></p>
        <div class="form-error" id="modalError" role="alert" hidden></div>
        <div class="modal-actions"><button type="button" class="secondary-button" data-cancel>Cancel</button><button type="submit" class="primary-button">${e ? 'Save changes' : 'Add event'}</button></div>
      </form>`;
    modalBackdrop.hidden = false;
    const f = modalBody.querySelector('#calendarForm');
    const sync = () => {
      const holiday = f.category.value === 'holiday';
      f.querySelector('[data-time]').hidden = holiday;
      f.querySelector('[data-details]').hidden = holiday;
      f.querySelector('[data-done-field]')?.toggleAttribute('hidden', holiday);
      f.querySelector('[data-clock]').hidden = holiday || f.all_day.checked;
      const until = f.querySelector('[data-repeat-until]');
      if (until) { until.hidden = !f.repeat.checked; if (f.repeat.checked && !f.repeat_until.value && f.date.value) f.repeat_until.value = addDays(f.date.value, 28); }
      const day = f.date.value, warn = f.querySelector('[data-cal-warning]');
      const quiet = !holiday && /^\d{4}-\d{2}-\d{2}$/.test(day) && (weekday(day) > 4 || isHoliday(day));
      warn.hidden = !quiet;
      warn.textContent = quiet ? `${weekday(day) > 4 ? 'This is a weekend' : 'This is a public holiday'}. The event is saved, but no morning alert is sent that day.` : '';
    };
    f.addEventListener('input', sync); f.addEventListener('change', sync); sync();
    f.querySelector('[data-cancel]').onclick = closeModal;
    f.title.focus();
    f.addEventListener('submit', async event => {
      event.preventDefault();
      const error = f.querySelector('#modalError'), holiday = f.category.value === 'holiday', allDay = holiday || f.all_day.checked;
      const body = {title: f.title.value.trim(), category: f.category.value, date: f.date.value, all_day: allDay,
        start_time: allDay ? null : f.start_time.value || null, end_time: allDay ? null : f.end_time.value || null,
        section: holiday ? '' : f.section.value, participants: holiday ? '' : f.participants.value, trainer: holiday ? '' : f.trainer.value, notes: f.notes.value};
      const problem = !body.title ? 'Give the event a title.' : !body.date ? 'Choose the event date.'
        : body.end_time && !body.start_time ? 'Add a start time before the end time.'
        : body.end_time && body.end_time <= body.start_time ? 'The end time must be after the start time.'
        : !e && f.repeat.checked && !(f.repeat_until.value > body.date) ? 'Choose when the weekly repeat ends, after the first date.' : '';
      if (problem) { error.textContent = problem; error.hidden = false; return; }
      if (e) body.done = holiday ? false : f.done.checked;
      if (!e && f.repeat.checked) body.repeat_until = f.repeat_until.value;
      dismissModal();
      if (body.date.slice(0, 7) !== state.month || body.date !== state.selected) select(body.date);
      const temp = -Date.now();
      try {
        const result = await optimistic(
          () => {
            if (e) Object.assign(find(e.id), body);
            else state.data.events.push({...body, id: temp, done: false, series_id: body.repeat_until ? 'pending' : null});
            sortEvents(state.data.events);
          },
          () => e ? api(`/api/safety-calendar/events/${e.id}`, 'PATCH', body) : api('/api/safety-calendar/events', 'POST', body),
          result => {
            if (e) Object.assign(find(e.id) || {}, result.event);
            else {
              const [from, to] = range(state.month);
              state.data.events = events().filter(x => x.id !== temp).concat(result.events.filter(x => x.date >= from && x.date <= to));
            }
            sortEvents(state.data.events);
          });
        const count = result.events?.length || 1;
        notify(result.warnings?.[0] || (e ? 'Event updated.' : count > 1 ? `${count} weekly events added.` : 'Event added.'));
      } catch { form(e ? find(e.id) || e : null, body.date); const box = modalBody.querySelector('#calendarForm'); if (box) Object.entries(body).forEach(([k, val]) => { const input = box.elements.namedItem(k); if (input && typeof val === 'string') input.value = val; }); }
    });
  }

  /* ---------- People on an event (Safety Committee, Executives, Admins) ---------- */
  let peopleCache = null;
  async function choosePeople(id) {
    const e = find(id);
    if (!e) return;
    modalBody.innerHTML = `<h2 id="modalTitle">People for ${esc(e.title)}</h2><p class="modal-description">${esc(longDay(e.date))}${e.start_time && !e.all_day ? ', ' + esc(when(e)) : ''}. Everyone you add gets a phone notification now and a reminder at 8am on the day.</p><div data-people-body>${SHEUI.skeleton('list', 3, 'Loading people')}</div>`;
    modalBackdrop.hidden = false;
    try { peopleCache = peopleCache || (await api('/api/safety-calendar/people')).people; }
    catch (error) { modalBody.querySelector('[data-people-body]').innerHTML = `<p class="form-error">${esc(error.message)}</p>`; return; }
    if (!modalBody.querySelector('[data-people-body]')) return;
    const chosen = new Set((e.people || []).map(p => p.id));
    const roles = {admin: 'Administrator', executive: 'Executive', user: 'User', safety_committee: 'Safety Committee'};
    modalBody.querySelector('[data-people-body]').innerHTML = `<form class="stacked-form cal-people-form" id="calendarPeople">
      <label>Find a person<input type="search" name="find" placeholder="Type a name" autocomplete="off"></label>
      <p class="cal-people-count" data-count role="status"></p>
      <ul class="cal-people-pick">${peopleCache.map(p => `<li data-name="${esc(p.name.toLowerCase())}"><label class="cal-check"><input type="checkbox" value="${p.id}" ${chosen.has(p.id) ? 'checked' : ''}><span>${esc(p.name)}<small>${roles[p.role] || ''}</small></span></label></li>`).join('')}</ul>
      <div class="form-error" id="modalError" role="alert" hidden></div>
      <div class="modal-actions"><button type="button" class="secondary-button" data-cancel>Cancel</button><button type="submit" class="primary-button">Save people</button></div></form>`;
    const f = modalBody.querySelector('#calendarPeople');
    const count = () => { const n = f.querySelectorAll('.cal-people-pick input:checked').length; f.querySelector('[data-count]').textContent = n ? `${n} ${n === 1 ? 'person' : 'people'} chosen` : 'No one chosen'; };
    count();
    f.addEventListener('change', count);
    f.find.addEventListener('input', () => { const q = f.find.value.trim().toLowerCase(); f.querySelectorAll('.cal-people-pick li').forEach(li => { li.hidden = q && !li.dataset.name.includes(q); }); });
    f.querySelector('[data-cancel]').onclick = closeModal;
    f.find.focus();
    f.addEventListener('submit', event => {
      event.preventDefault();
      const ids = [...f.querySelectorAll('.cal-people-pick input:checked')].map(i => Number(i.value));
      const names = new Map(peopleCache.map(p => [p.id, p.name]));
      const before = new Set((e.people || []).map(p => p.id)), added = ids.filter(i => !before.has(i)).length;
      dismissModal();
      optimistic(() => { const x = find(e.id); if (x) x.people = ids.map(i => (x.people || []).find(p => p.id === i) || {id: i, name: names.get(i) || ''}); },
        () => api(`/api/safety-calendar/events/${e.id}/people`, 'PATCH', {user_ids: ids}),
        result => { const x = find(e.id); if (x) x.people = result.event.people; })
        .then(() => notify(added ? `People saved. A phone notification goes to ${added === 1 ? 'the new person' : 'the ' + added + ' new people'} where event notifications are on.` : 'People saved.')).catch(() => {});
    });
  }

  /* ---------- Event notifications on this phone (any account) ---------- */
  const PUSH_SCOPE = '/calendar-push/';
  const BELL = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10.3 20a1.9 1.9 0 0 0 3.4 0"/></svg>';
  async function deviceSubscription() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return null;
    const registration = await navigator.serviceWorker.getRegistration(PUSH_SCOPE);
    return registration ? registration.pushManager.getSubscription() : null;
  }
  async function alertsOn() {
    try { return 'Notification' in window && Notification.permission === 'granted' && Boolean(await deviceSubscription()); }
    catch { return false; }
  }
  async function syncBell() {
    const bell = document.getElementById('eventBell');
    if (!bell || !currentUser) return;
    if (currentUser.role === 'redtag_pic') { bell.hidden = true; return; }  // no calendar on this account
    const on = await alertsOn();
    bell.hidden = false;
    bell.classList.toggle('is-off', !on);
    bell.setAttribute('aria-label', on ? 'Event notifications are on. Open settings.' : 'Event notifications are off. Turn them on in settings.');
    bell.title = on ? 'Event notifications on' : 'Turn on event notifications';
    document.querySelectorAll('[data-event-alerts]').forEach(card => paintSettings(card, on));
  }
  function paintSettings(card, on) {
    const toggle = card.querySelector('[data-event-alerts-toggle]');
    toggle.setAttribute('aria-checked', String(on));
    card.querySelector('[data-event-alerts-state]').textContent = on ? 'On for this phone' : 'Off for this phone';
  }
  function settingsCard() {
    return `<section class="settings-card event-alerts-card" id="eventNotifications" data-event-alerts>
      <div class="event-alerts-head"><span class="event-alerts-bell">${BELL}</span><div><h2>Event notifications</h2><p>Get a phone notification when you're added to a Safety Calendar event, and a reminder at 8am on the day.</p></div></div>
      <button type="button" class="event-alerts-switch" role="switch" aria-checked="false" data-event-alerts-toggle><span class="event-alerts-track"><i></i></span><span data-event-alerts-state>Off for this phone</span></button>
      <p class="field-hint">Turn this on for each phone you use. On iPhone, install SHE Digital to the Home Screen first (see below), then open it from there.</p>
      <p class="event-alerts-status" data-event-alerts-status role="status"></p>
      ${currentUser?.role === 'admin' ? `<div class="event-alerts-dev">
        <h3>Developer test</h3>
        <p class="field-hint">Sends a test notification now to every phone with SHE Digital notifications turned on, for all accounts.</p>
        <button type="button" class="secondary-button" data-event-alerts-test>Send test notification to all phones</button>
        <p class="event-alerts-status" data-event-alerts-test-status role="status"></p>
      </div>` : ''}
    </section>`;
  }
  async function turnOn() {
    const subscription = await SHEReportAlerts.subscribeDevice(PUSH_SCOPE, () => api('/api/safety-calendar/push'));
    await api('/api/safety-calendar/push/subscribe', 'POST', {subscription: subscription.toJSON()});
  }
  async function turnOff() {
    const subscription = await deviceSubscription();
    if (subscription) {
      await api('/api/safety-calendar/push/unsubscribe', 'POST', {endpoint: subscription.endpoint});
      await subscription.unsubscribe();
    }
  }
  function bindSettings(root) {
    const card = root.querySelector('[data-event-alerts]');
    if (!card) return;
    const toggle = card.querySelector('[data-event-alerts-toggle]'), status = card.querySelector('[data-event-alerts-status]');
    toggle.addEventListener('click', async () => {
      const wanted = toggle.getAttribute('aria-checked') !== 'true';
      toggle.disabled = true; status.textContent = '';
      paintSettings(card, wanted);
      try {
        if (wanted) await turnOn(); else await turnOff();
        notify(wanted ? 'Event notifications enabled on this phone.' : 'Event notifications turned off on this phone.');
      } catch (error) { status.textContent = error.message; }
      finally { toggle.disabled = false; syncBell(); }
    });
    const test = card.querySelector('[data-event-alerts-test]');
    if (test) test.addEventListener('click', async () => {
      const out = card.querySelector('[data-event-alerts-test-status]');
      if (!confirm('Send a test notification to every phone now?')) return;
      test.disabled = true; out.textContent = 'Sending…';
      try {
        const r = await api('/api/safety-calendar/push/test', 'POST', {});
        out.textContent = r.sent + r.failed + r.removed === 0
          ? 'No phones have notifications turned on yet.'
          : `Sent to ${r.sent} phone${r.sent === 1 ? '' : 's'} (${r.accounts} account${r.accounts === 1 ? '' : 's'}).`
            + (r.failed ? ` ${r.failed} failed.` : '') + (r.removed ? ` ${r.removed} expired phone${r.removed === 1 ? '' : 's'} removed.` : '');
      } catch (error) { out.textContent = error.message; }
      finally { test.disabled = false; }
    });
    if (location.hash.includes('notifications')) requestAnimationFrame(() => card.scrollIntoView({block: 'center', behavior: moving() ? 'smooth' : 'auto'}));
    syncBell();
  }

  /* ---------- My upcoming events (home pages) ---------- */
  async function loadMine(host) {
    if (!host) return;
    try {
      const result = await api('/api/safety-calendar/mine');
      if (!host.isConnected) return;
      if (!result.events.length) { host.hidden = true; return; }
      host.hidden = false;
      host.innerHTML = `<div class="exec-section-heading"><h2>My upcoming events</h2><a href="#/safety-calendar">Open calendar</a></div>
        <ul class="cal-home-list">${result.events.map(e => `<li class="is-${e.category}"><a href="#/safety-calendar?date=${e.date}"><span>${esc(e.date === result.today ? 'Today' : utc(e.date).toLocaleDateString('en-MY', {weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC'}))}${e.start_time && !e.all_day ? '<br>' + esc(clock(e.start_time)) : ''}</span><strong>${esc(e.title)}</strong>${e.section ? `<small>${esc(e.section)}</small>` : ''}</a></li>`).join('')}</ul>`;
    } catch { host.hidden = true; }
  }

  /* ---------- Morning alert opt-in (Executives) ---------- */
  function alertStrip() {
    if (currentUser?.role !== 'executive') return '';
    return `<p class="cal-alert-strip">${icon('clock', 16)}<span>Today's events reach your phone at 8am on working days.</span><button type="button" class="cal-text-button" data-cal-push>Turn on for this phone</button></p>`;
  }
  async function enablePush(button) {
    button.disabled = true;
    try {
      await turnOn();  // the same Event notifications switch as My Account, which the 8am digest uses
      syncBell();
      notify('Phone notifications enabled on this device.');
      button.textContent = 'On for this phone';
    } catch (error) { notify(error.message); button.disabled = false; }
  }

  /* ---------- Page ---------- */
  function bind() {
    root.addEventListener('click', event => {
      const t = event.target;
      const pick = t.closest('[data-pick]'), chipEl = t.closest('[data-chip]'), add = t.closest('[data-add]');
      if (add) { form(null, add.dataset.add); return; }
      if (chipEl) {
        const e = find(chipEl.dataset.chip);
        if (!e) return;
        if (document.fullscreenElement) return;
        select(e.date, {scroll: true});
        const target = root.querySelector(`.cal-event[data-event="${e.id}"]`);
        if (target && moving()) target.animate([{boxShadow: '0 0 0 3px var(--cal-focus)'}, {boxShadow: '0 0 0 0 transparent'}], {duration: 900, easing: EASE});
        return;
      }
      if (pick) { select(pick.dataset.pick, {scroll: true}); return; }
      const day = t.closest('.cal-day');
      if (day && !document.fullscreenElement) { select(day.dataset.day, {scroll: true}); return; }
      const edit = t.closest('[data-edit]');
      if (edit) { form(find(edit.dataset.edit)); return; }
      const del = t.closest('[data-delete]');
      if (del) { removeEvent(del.dataset.delete); return; }
      const people = t.closest('[data-people]');
      if (people) { choosePeople(people.dataset.people); return; }
      const holiday = t.closest('[data-holiday]');
      if (holiday) { hideHoliday(holiday.dataset.holiday, holiday.dataset.holidayName, holiday.dataset.hidden !== '1'); return; }
      const push = t.closest('[data-cal-push]');
      if (push) enablePush(push);
    });
    root.addEventListener('change', event => {
      const done = event.target.closest('[data-done]');
      if (done) toggleDone(done.dataset.done, done.checked);
    });
    root.addEventListener('keydown', event => {
      const num = event.target.closest('.cal-num');
      if (!num || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
      event.preventDefault();
      const step = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[event.key], key = addDays(num.dataset.pick, step);
      select(key);
      requestAnimationFrame(() => root.querySelector(`.cal-num[data-pick="${key}"]`)?.focus());
    });
    const go = by => { const month = shiftMonth(state.month, by); state.direction = by; state.month = month; state.selected = month === todayKey().slice(0, 7) ? todayKey() : month + '-01'; draw(); load(); };
    root.querySelector('[data-cal-prev]').onclick = () => go(-1);
    root.querySelector('[data-cal-next]').onclick = () => go(1);
    root.querySelector('[data-cal-today]').onclick = () => select(todayKey());
    root.querySelector('[data-cal-present]').onclick = () => {
      if (document.fullscreenElement) document.exitFullscreen(); else root.querySelector('[data-cal-board]').requestFullscreen?.().catch(() => {});
    };
  }
  function syncPresent() {
    document.querySelectorAll('[data-cal-present]').forEach(button => {
      const on = Boolean(document.fullscreenElement);
      button.innerHTML = on ? SHRINK : EXPAND;
      button.setAttribute('aria-label', on ? 'Exit full screen' : 'Show the board full screen');
      button.title = on ? 'Exit full screen' : 'Show the board full screen';
    });
  }
  document.addEventListener('fullscreenchange', syncPresent);

  function render() {
    const asked = new URLSearchParams(location.hash.split('?')[1] || '').get('date');
    const start = /^20\d{2}-\d{2}-\d{2}$/.test(asked || '') ? asked : (state.selected || todayKey());
    state.selected = start; state.month = start.slice(0, 7); state.data = null; state.direction = 0;
    content.innerHTML = `<div class="page inner-page cal-page">
      <div class="cal-board" data-cal-board>
        <div class="cal-toolbar">
          <div class="cal-month"><button type="button" class="cal-step" data-cal-prev aria-label="Previous month">${icon('chevron', 18)}</button>
            <h1 data-cal-title>${esc(monthName(state.month))}</h1>
            <button type="button" class="cal-step" data-cal-next aria-label="Next month">${icon('chevron', 18)}</button></div>
          <span class="cal-dept">SHE Safety Calendar</span>
          <button type="button" class="cal-step cal-present" data-cal-present aria-label="Show the board full screen" title="Show the board full screen">${EXPAND}</button>
        </div>
        <section class="cal-sheet" data-cal-sheet aria-busy="true">${SHEUI.skeleton('cards', 1, 'Loading the calendar')}</section>
        <ul class="cal-legend" aria-label="Categories">${Object.entries(CATEGORIES).map(([key, label]) => `<li class="is-${key}"><i></i>${label}</li>`).join('')}</ul>
      </div>
      <aside class="cal-panel" data-cal-panel aria-live="polite"></aside>
      ${alertStrip()}
      <p class="form-error" data-cal-error role="alert" hidden></p>
      <button type="button" class="cal-today-button" data-cal-today>Today</button>
    </div>`;
    root = content.querySelector('.cal-page');
    bind(); syncPresent(); load();
    clearInterval(state.timer);
    state.timer = setInterval(() => {
      if (!root?.isConnected) { clearInterval(state.timer); return; }
      if (!document.hidden && modalBackdrop.hidden) load({quiet: true});
    }, 60000);
  }

  /* ---------- Executive home: today's events ---------- */
  async function loadTodayCard(host) {
    if (!host) return;
    try {
      const today = await api('/api/safety-calendar/today');
      if (!host.isConnected) return;
      const list = today.events;
      host.innerHTML = `<div class="exec-section-heading"><h2>Today's SHE events</h2><a href="#/safety-calendar">Open calendar</a></div>
        ${today.holidays.length ? `<p class="cal-home-ph">Public holiday: ${esc(today.holidays.join(', '))}</p>` : ''}
        ${list.length ? `<ul class="cal-home-list">${list.map(e => `<li class="is-${e.category}${e.done ? ' is-done' : ''}"><a href="#/safety-calendar?date=${today.date}"><span>${esc(when(e))}</span><strong>${esc(e.title)}</strong>${e.section ? `<small>${esc(e.section)}</small>` : ''}</a></li>`).join('')}</ul>`
          : '<p class="cal-home-empty">Nothing scheduled today.</p>'}`;
    } catch { host.hidden = true; }
  }

  return {render, loadTodayCard, loadMine, settingsCard, bindSettings, syncBell, BELL};
})();
