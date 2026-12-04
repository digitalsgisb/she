/* The page a printed red tag's QR opens: no sign-in. The PIC reads the hazard, says what was
   done, adds an after photo and sends it to SHE. Only SHE closes the tag, in the app. */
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
  let data = null, photo = '', photoReady = Promise.resolve(), sequence = 0;

  async function request(method, body) {
    const response = await fetch(api + (method === 'POST' ? '/updates' : ''), {method, headers: body ? {'Content-Type': 'application/json'} : {}, body: body && JSON.stringify(body)});
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || 'Something went wrong. Check your connection and try again.');
    return result;
  }

  function history(updates) {
    if (!updates.length) return '<p class="tag-quiet">No action recorded yet.</p>';
    return `<ol class="tag-history">${updates.slice().reverse().map(u => `<li class="is-${tone(u.status)}"><div><strong>${esc(u.actor)}</strong><span>${esc(label(u.status))}</span></div><time>${esc(when(u.created_at))}</time><p>${esc(u.note)}</p>${u.has_after_photo ? `<a href="${api}/updates/${u.id}/photo" target="_blank" rel="noopener"><img src="${api}/updates/${u.id}/photo" alt="After photo" loading="lazy"></a>` : ''}</li>`).join('')}</ol>`;
  }

  function form(f) {
    if (closed(f.status)) return `<section class="tag-done"><strong>This red tag is ${esc(f.status.toLowerCase())}.</strong><p>SHE has verified the fix. Nothing else is needed.</p></section>`;
    let name = '';
    try { name = localStorage.getItem('she-tag-name') || ''; } catch { /* Private mode: type the name each time. */ }
    return `<form class="tag-form" novalidate>
      <h2>${f.status === REVIEW ? 'Add another update' : 'Update the action'}</h2>
      ${f.status === REVIEW ? '<p class="tag-quiet">Your last update is waiting for SHE to verify. Send another if something changed.</p>' : ''}
      <label>What did you do?<textarea name="note" rows="4" maxlength="2000" required placeholder="For example: Replaced the broken pallet and cleared the lane."></textarea></label>
      <fieldset class="tag-photo"><legend>After photo</legend>
        <div class="tag-photo-choices"><label class="tag-photo-choice">Take a photo<input name="camera" type="file" accept="image/jpeg,image/png,image/webp" capture="environment"></label><label class="tag-photo-choice">Choose from gallery<input name="gallery" type="file" accept="image/jpeg,image/png,image/webp"></label></div>
        <img class="tag-preview" alt="Your after photo" hidden></fieldset>
      <label>Your name<input name="name" maxlength="80" autocomplete="name" required value="${esc(name || (f.pic !== 'Not recorded' ? f.pic : ''))}"></label>
      <p class="tag-error" role="alert" hidden></p>
      <button type="submit" class="primary-button" data-status="${REVIEW}">Send to SHE for verification</button>
      <button type="submit" class="secondary-button" data-status="In progress">Save as in progress</button>
    </form>`;
  }

  function render() {
    const f = data.finding, t = tone(f.status);
    root.innerHTML = `<article class="tag-card">
      <header class="tag-band"><span>Red tag</span><strong>${esc(f.red_tag_id)}</strong></header>
      <div class="tag-status is-${t}">${esc(label(f.status))}</div>
      <a class="tag-before" href="${api}/photo" target="_blank" rel="noopener"><img src="${api}/photo" alt="Before photo of the hazard"></a>
      <section class="tag-body">
        <h1>${esc(f.hazard)}</h1>
        <dl class="tag-facts"><div><dt>Area</dt><dd>${esc(f.section)}${f.machine && f.machine !== 'Not recorded' ? `, ${esc(f.machine)}` : ''}</dd></div><div><dt>PIC</dt><dd>${esc(f.pic)}</dd></div><div><dt>Found</dt><dd>${esc(date(f.finding_date))}</dd></div><div><dt>Rank</dt><dd>${esc(f.rank)}${f.type_of_stop && f.type_of_stop !== 'Not recorded' ? `, ${esc(f.type_of_stop)}` : ''}</dd></div></dl>
        <div class="tag-todo"><h2>What should be done</h2><p>${esc(f.recommendation)}</p></div>
      </section></article>
      ${form(f)}
      <section class="tag-section"><h2>Action history</h2>${history(data.updates)}</section>`;
    root.removeAttribute('aria-busy');
    bind();
  }

  function bind() {
    const el = root.querySelector('.tag-form');
    if (!el) return;
    const preview = el.querySelector('.tag-preview'), error = el.querySelector('.tag-error');
    const fail = message => { error.textContent = message; error.hidden = false; error.scrollIntoView({block: 'center', behavior: 'smooth'}); };
    el.querySelectorAll('input[type=file]').forEach(input => input.addEventListener('change', () => {
      const run = ++sequence, file = input.files[0];
      photo = ''; preview.hidden = true; error.hidden = true;
      if (!file) return;
      photoReady = shrink(file).then(result => { if (run === sequence) { photo = result; preview.src = result; preview.hidden = false; el.querySelectorAll('.tag-photo-choice').forEach(c => c.classList.toggle('is-chosen', c.contains(input))); } });
      photoReady.catch(e => fail(e.message));
    }));
    el.addEventListener('submit', async event => {
      event.preventDefault();
      const status = event.submitter?.dataset.status || REVIEW, buttons = el.querySelectorAll('button');
      const note = el.elements.note.value.trim(), name = el.elements.name.value.trim();
      error.hidden = true;
      if (!note) { el.elements.note.focus(); return fail('Describe what was done.'); }
      if (!name) { el.elements.name.focus(); return fail('Add your name so SHE knows who fixed it.'); }
      buttons.forEach(b => { b.disabled = true; }); const original = event.submitter?.textContent;
      if (event.submitter) event.submitter.textContent = 'Sending…';
      try {
        await photoReady;
        if (status === REVIEW && !photo) throw new Error('Add an after photo to send your action to SHE.');
        await request('POST', {status, note, name, revision: data.finding.revision, ...(photo ? {after_photo: photo} : {})});
        try { localStorage.setItem('she-tag-name', name); } catch { /* Not saved; fine. */ }
        photo = '';
        data = await request('GET');
        render();
        const done = document.createElement('p');
        done.className = 'tag-sent'; done.setAttribute('role', 'status');
        done.textContent = status === REVIEW ? 'Sent. SHE will check the fix and close the tag.' : 'Saved as in progress.';
        root.querySelector('.tag-card').after(done);
        done.scrollIntoView({block: 'center', behavior: 'smooth'});
      } catch (e) { fail(e.message); buttons.forEach(b => { b.disabled = false; }); if (event.submitter) event.submitter.textContent = original; }
    });
  }

  /* Phone photos: resized to 1,600 px and compressed to stay under the 2 MB limit. */
  async function shrink(file) {
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 30000000) throw new Error('Choose a JPEG, PNG or WebP photo up to 30 MB.');
    const source = await new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = () => reject(new Error('This photo could not be read. Take a new photo.')); r.readAsDataURL(file); });
    const img = await new Promise((resolve, reject) => { const i = new Image(); i.onload = () => resolve(i); i.onerror = () => reject(new Error('This photo could not be opened. Take a new photo.')); i.src = source; });
    if (file.size <= 2000000 && Math.max(img.naturalWidth, img.naturalHeight) <= 1600) return source;
    const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale)); canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const context = canvas.getContext('2d'); context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height); context.drawImage(img, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.88, 0.75, 0.6]) { const result = canvas.toDataURL('image/jpeg', quality); if (result.length <= 2666000) return result; }
    throw new Error('This photo is still too large. Take a closer photo.');
  }

  request('GET').then(result => { data = result; render(); }).catch(error => {
    root.removeAttribute('aria-busy');
    root.innerHTML = `<section class="tag-missing"><strong>This red tag can't be opened.</strong><p>${esc(error.message)}</p></section>`;
  });
})();
