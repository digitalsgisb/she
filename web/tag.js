/* The page a printed red tag's QR opens: no sign-in. The PIC reads the hazard, says what was
   done and adds an after photo, which closes the tag. */
(() => {
  const root = document.getElementById('tagRoot');
  const [, , id, signature] = location.pathname.split('/');
  const api = `/api/public/red-tags/${id}/${signature}`;
  const TZ = 'Asia/Kuala_Lumpur';
  const REVIEW = 'Action taken · awaiting review';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const when = seconds => new Date(seconds * 1000).toLocaleString('en-MY', {timeZone: TZ, day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit'});
  const date = key => new Date(key + 'T12:00:00+08:00').toLocaleDateString('en-MY', {timeZone: TZ, day: 'numeric', month: 'long', year: 'numeric'});
  const closed = status => ['Resolved', 'Closed'].includes(status);
  const tone = status => closed(status) ? 'closed' : status === 'Open' ? 'open' : 'progress';
  const label = status => status === REVIEW ? 'Waiting for SHE to verify' : status;
  let data = null, media = null;

  async function request(method, body) {
    const response = await fetch(api + (method === 'POST' ? '/updates' : ''), {method, headers: body ? {'Content-Type': 'application/json'} : {}, body: body && JSON.stringify(body)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'Something went wrong. Check your connection and try again.');
    return result;
  }

  function history(updates) {
    if (!updates.length) return '<p class="tag-quiet">No action recorded yet.</p>';
    return `<ol class="tag-history">${updates.slice().reverse().map(u => `<li class="is-${tone(u.status)}"><div><strong>${esc(u.actor)}</strong><span>${esc(label(u.status))}</span></div><time>${esc(when(u.created_at))}</time><p>${esc(u.note)}</p>${SHEMediaPicker.gallery(u.media || (u.has_after_photo ? [{kind: 'photo', url: `${api}/updates/${u.id}/photo`}] : []), {label: 'After'})}</li>`).join('')}</ol>`;
  }

  function form(f) {
    if (closed(f.status)) return `<section class="tag-done"><strong>This red tag is ${esc(f.status.toLowerCase())}.</strong><p>The fix is recorded. Nothing else is needed.</p></section>`;
    let name = '';
    try { name = localStorage.getItem('she-tag-name') || ''; } catch { /* Private mode: type the name each time. */ }
    return `<form class="tag-form" novalidate>
      <h2>Close this red tag</h2>
      <p class="tag-quiet">Fixed it? Say what you did and add an after photo. Not finished yet? Save it as in progress.</p>
      <label>What did you do?<textarea name="note" rows="4" maxlength="2000" required placeholder="For example: Replaced the broken pallet and cleared the lane."></textarea></label>
      <div class="tag-media" data-media-after></div>
      <label>Your name<input name="name" maxlength="80" autocomplete="name" required value="${esc(name || (f.pic !== 'Not recorded' ? f.pic : ''))}"></label>
      <p class="tag-error" role="alert" hidden></p>
      <button type="submit" class="primary-button" data-status="Closed">Close red tag</button>
      <button type="submit" class="secondary-button" data-status="In progress">Save as in progress</button>
    </form>`;
  }

  function render() {
    const f = data.finding, t = tone(f.status);
    root.innerHTML = `<article class="tag-card">
      <header class="tag-band"><span>Red tag</span><strong>${esc(f.red_tag_id)}</strong></header>
      <div class="tag-status is-${t}">${esc(label(f.status))}</div>
      <div class="tag-before">${SHEMediaPicker.gallery(f.media || [{kind: 'photo', url: `${api}/photo`}], {label: 'Before'})}</div>
      <section class="tag-body">
        <h1>${esc(f.hazard)}</h1>
        <dl class="tag-facts"><div><dt>Area</dt><dd>${esc(f.section)}${f.machine && f.machine !== 'Not recorded' ? `, ${esc(f.machine)}` : ''}</dd></div><div><dt>PIC</dt><dd>${esc(f.pic)}</dd></div><div><dt>Found</dt><dd>${esc(date(f.finding_date))}</dd></div><div><dt>Rank</dt><dd>${esc(f.rank)}${f.type_of_stop && f.type_of_stop !== 'Not recorded' ? `, ${esc(f.type_of_stop)}` : ''}</dd></div></dl>
        <div class="tag-todo"><h2>What should be done</h2><p>${esc(f.recommendation)}</p></div>
      </section></article>
      ${f.status === 'Open' && f.return_note ? `<section class="tag-returned"><strong>Returned by SHE</strong><p>${esc(f.return_note)}</p></section>` : ''}
      ${form(f)}
      <section class="tag-section"><h2>Action history</h2>${history(data.updates)}</section>`;
    root.removeAttribute('aria-busy');
    bind();
  }

  function bind() {
    const el = root.querySelector('.tag-form');
    if (!el) return;
    const error = el.querySelector('.tag-error');
    const fail = message => { error.textContent = message; error.hidden = false; error.scrollIntoView({block: 'center', behavior: 'smooth'}); };
    media = SHEMediaPicker.mount(el.querySelector('[data-media-after]'), {label: 'After photos and video'});
    el.addEventListener('submit', async event => {
      event.preventDefault();
      const status = event.submitter?.dataset.status || 'Closed', buttons = el.querySelectorAll('button');
      const note = el.elements.note.value.trim(), name = el.elements.name.value.trim();
      error.hidden = true;
      if (!note) { el.elements.note.focus(); return fail('Describe what was done.'); }
      if (!name) { el.elements.name.focus(); return fail('Add your name so SHE knows who fixed it.'); }
      buttons.forEach(b => { b.disabled = true; }); const original = event.submitter?.textContent;
      if (event.submitter) event.submitter.textContent = 'Sending…';
      try {
        const evidence = await media.value();
        if (status === 'Closed' && !evidence.photos.length) throw new Error('Add an after photo to close this red tag.');
        await request('POST', {status, note, name, revision: data.finding.revision,
          ...(evidence.photos.length ? {after_photos: evidence.photos} : {}), ...(evidence.video ? {after_video: evidence.video} : {})});
        try { localStorage.setItem('she-tag-name', name); } catch { /* Not saved; fine. */ }
        data = await request('GET');
        render();
        const done = document.createElement('p');
        done.className = 'tag-sent'; done.setAttribute('role', 'status');
        done.textContent = status === 'Closed' ? 'Closed. Thank you for fixing it.' : 'Saved as in progress.';
        root.querySelector('.tag-card').after(done);
        done.scrollIntoView({block: 'center', behavior: 'smooth'});
      } catch (e) { fail(e.message); buttons.forEach(b => { b.disabled = false; }); if (event.submitter) event.submitter.textContent = original; }
    });
  }


  request('GET').then(result => { data = result; render(); }).catch(error => {
    root.removeAttribute('aria-busy');
    root.innerHTML = `<section class="tag-missing"><strong>This red tag can't be opened.</strong><p>${esc(error.message)}</p></section>`;
  });
})();
