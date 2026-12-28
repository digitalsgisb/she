/* Evidence picker for red tags: up to five photos (the first is the cover and the printed photo)
   and one short video. Used by the new red tag form, the PIC's update in the app and the QR page,
   so it carries its own helpers and needs nothing else from the app. */
const SHEMediaPicker = (() => {
  const MAX_PHOTOS = 5, VIDEO_BYTES = 25000000, VIDEO_SECONDS = 30;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);
  const svg = path => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
  const ICONS = {
    camera: svg('<path d="M14 4h-4L8 7H4a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-4l-2-3Z"/><circle cx="12" cy="13" r="3.5"/>'),
    gallery: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 16-5-5-9 9"/>'),
    video: svg('<rect x="2" y="6" width="14" height="12" rx="2"/><path d="m16 10 6-3v10l-6-3"/>'),
    remove: svg('<path d="M6 6l12 12M18 6 6 18"/>')
  };

  /* Phone photos: resized to 1,600 px and compressed to stay under the 2 MB limit. */
  async function shrink(file) {
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 30000000) throw new Error('Choose JPEG, PNG or WebP photos up to 30 MB each.');
    const source = await new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = () => reject(new Error('A photo could not be read. Choose it again.')); r.readAsDataURL(file); });
    const img = await new Promise((resolve, reject) => { const i = new Image(); i.onload = () => resolve(i); i.onerror = () => reject(new Error('A photo could not be opened. Take a new photo.')); i.src = source; });
    if (file.size <= 2000000 && Math.max(img.naturalWidth, img.naturalHeight) <= 1600) return source;
    const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(img.naturalWidth * scale)); canvas.height = Math.max(1, Math.round(img.naturalHeight * scale));
    const context = canvas.getContext('2d'); context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height); context.drawImage(img, 0, 0, canvas.width, canvas.height);
    for (const quality of [0.86, 0.76, 0.66, 0.56]) { const result = canvas.toDataURL('image/jpeg', quality); if (result.length * 0.75 <= 1950000) return result; }
    throw new Error('A photo is still too large. Take a closer photo.');
  }

  const duration = url => new Promise(resolve => {
    const probe = document.createElement('video'); probe.preload = 'metadata'; probe.muted = true;
    probe.onloadedmetadata = () => resolve(probe.duration); probe.onerror = () => resolve(NaN); probe.src = url;
  });
  const clock = seconds => Number.isFinite(seconds) ? Math.floor(seconds / 60) + ':' + String(Math.round(seconds % 60)).padStart(2, '0') : '';
  const readData = file => new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = () => reject(new Error('The video could not be read. Choose it again.')); r.readAsDataURL(file); });
  const videoMime = file => file.type || (/\.mov$/i.test(file.name) ? 'video/quicktime' : /\.mp4$/i.test(file.name) ? 'video/mp4' : '');

  function mount(host, {label = 'Photos and video', required = false, requiredMessage = 'Add at least one photo.', onChange = () => {}} = {}) {
    const state = {photos: [], video: null, pending: new Set(), fresh: new Set()};
    host.classList.add('media-picker');
    host.innerHTML = `<div class="media-head"><span class="media-label">${esc(label)}</span><span class="media-count" aria-live="polite"></span></div>
      <ul class="media-tiles" role="list"></ul>
      <div class="media-actions">
        <label class="media-add">${ICONS.camera}<span>Take photo</span><input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" data-media-camera></label>
        <label class="media-add">${ICONS.gallery}<span>Choose photos</span><input type="file" accept="image/jpeg,image/png,image/webp" multiple data-media-gallery></label>
        <label class="media-add">${ICONS.video}<span>Add video</span><input type="file" accept="video/mp4,video/quicktime,video/webm" data-media-video></label>
      </div>
      <input class="media-check" tabindex="-1" aria-hidden="true" ${required ? 'required' : ''}>
      <p class="media-hint">Up to ${MAX_PHOTOS} photos and one video of ${VIDEO_SECONDS} seconds or less. The first photo is printed on the tag.</p>
      <p class="media-error" role="alert" hidden></p>`;
    const tiles = host.querySelector('.media-tiles'), count = host.querySelector('.media-count'), check = host.querySelector('.media-check'), error = host.querySelector('.media-error');
    const fail = message => { error.textContent = message; error.hidden = !message; };

    function draw() {
      tiles.innerHTML = state.photos.map((photo, i) => `<li class="media-tile${i === 0 ? ' is-cover' : ''}${state.fresh.has(photo) ? ' is-new' : ''}"><img src="${esc(photo)}" alt="Photo ${i + 1}">${i === 0 ? '<span class="media-badge">Cover</span>' : ''}<button type="button" class="media-remove" data-remove-photo="${i}" aria-label="Remove photo ${i + 1}">${ICONS.remove}</button></li>`).join('')
        + [...state.pending].map(() => '<li class="media-tile is-loading" aria-label="Preparing photo"><span></span></li>').join('')
        + (state.video ? `<li class="media-tile is-video${state.fresh.has(state.video.url) ? ' is-new' : ''}"><video src="${esc(state.video.url)}" muted playsinline preload="metadata"></video><span class="media-badge">${ICONS.video}${esc(clock(state.video.seconds))}</span><button type="button" class="media-remove" data-remove-video aria-label="Remove video">${ICONS.remove}</button></li>` : '');
      const full = state.photos.length + state.pending.size >= MAX_PHOTOS;
      host.querySelector('[data-media-camera]').disabled = full; host.querySelector('[data-media-gallery]').disabled = full;
      host.querySelector('[data-media-video]').disabled = Boolean(state.video);
      host.querySelectorAll('.media-add').forEach(add => add.classList.toggle('is-off', add.querySelector('input').disabled));
      count.textContent = state.photos.length || state.video ? `${state.photos.length} of ${MAX_PHOTOS} photos${state.video ? ' · 1 video' : ''}` : '';
      check.value = state.photos.length ? 'ok' : '';
      check.setCustomValidity(required && !state.photos.length ? requiredMessage : '');
      tiles.hidden = !tiles.children.length;
      state.fresh.clear();
    }

    async function addPhotos(files) {
      fail('');
      const room = MAX_PHOTOS - state.photos.length - state.pending.size;
      if (files.length > room) fail(room ? `Only ${room} more photo${room === 1 ? '' : 's'} can be added. The first ${room} were kept.` : 'Five photos is the limit. Remove one to add another.');
      await Promise.all(files.slice(0, Math.max(0, room)).map(async file => {
        const token = {}; state.pending.add(token); draw();
        try { const photo = await shrink(file); state.photos.push(photo); state.fresh.add(photo); }
        catch (e) { fail(e.message); }
        finally { state.pending.delete(token); draw(); onChange(); }
      }));
    }

    async function addVideo(file) {
      fail('');
      const mime = videoMime(file);
      if (!['video/mp4', 'video/quicktime', 'video/webm'].includes(mime)) return fail('Choose an MP4, MOV or WebM video.');
      if (file.size > VIDEO_BYTES) return fail('That video is over 25 MB. Record a shorter clip, about 30 seconds.');
      const url = URL.createObjectURL(file), seconds = await duration(url);
      if (seconds > VIDEO_SECONDS + 1) { URL.revokeObjectURL(url); return fail(`That video is ${clock(seconds)} long. Keep it to ${VIDEO_SECONDS} seconds.`); }
      state.video = {file, url, seconds, mime}; state.fresh.add(url); draw(); onChange();
    }

    host.addEventListener('change', event => {
      const input = event.target;
      if (input.matches('[data-media-camera],[data-media-gallery]')) addPhotos([...input.files]);
      if (input.matches('[data-media-video]') && input.files[0]) addVideo(input.files[0]);
      if (input.type === 'file') input.value = '';
    });
    host.addEventListener('click', event => {
      const photo = event.target.closest('[data-remove-photo]');
      if (photo) { state.photos.splice(Number(photo.dataset.removePhoto), 1); fail(''); draw(); onChange(); }
      if (event.target.closest('[data-remove-video]')) { URL.revokeObjectURL(state.video.url); state.video = null; fail(''); draw(); onChange(); }
    });
    draw();

    return {
      /* Waits for photos still being prepared, then returns {photos, video} with the video as a data URL. */
      async value() {
        while (state.pending.size) await new Promise(resolve => setTimeout(resolve, 60));
        let video = '';
        if (state.video) { const data = await readData(state.video.file); video = data.replace(/^data:[^;]*;/, 'data:' + state.video.mime + ';'); }
        return {photos: [...state.photos], video};
      },
      photos: () => [...state.photos],
      hasVideo: () => Boolean(state.video),
      restore(photos) { state.photos = (photos || []).filter(p => typeof p === 'string').slice(0, MAX_PHOTOS); draw(); },
      clear() { if (state.video) URL.revokeObjectURL(state.video.url); state.photos = []; state.video = null; fail(''); draw(); },
      check
    };
  }

  /* A strip of saved evidence: photos open in a popup, videos play in place. */
  function gallery(items, {label = 'Photos'} = {}) {
    if (!items || !items.length) return '';
    return `<div class="media-gallery" role="list" aria-label="${esc(label)}">${items.map((item, i) => item.kind === 'video'
      ? `<div class="media-shot is-video" role="listitem"><video src="${esc(item.url)}" controls playsinline preload="metadata"></video></div>`
      : `<a class="media-shot${i === 0 ? ' is-first' : ''}" role="listitem" href="${esc(item.url)}" target="_blank" rel="noopener"><img src="${esc(item.url)}" alt="${esc(label)} ${i + 1}" loading="lazy"></a>`).join('')}</div>`;
  }

  /* Saved red tag photos open in a popup over the page. The installed app has no address bar or
     Back button, so a photo on its own page leaves people stuck. Other modules are untouched. */
  const PHOTO_LINK = 'a[href^="/api/red-tags/"],a[href^="/api/public/red-tags/"]';
  const photoLink = node => { const link = node.closest?.(PHOTO_LINK); return link?.querySelector('img') ? link : null; };

  function view(link) {
    const group = link.closest('.media-gallery'), links = group ? [...group.querySelectorAll(PHOTO_LINK)].filter(photoLink) : [link];
    let index = links.indexOf(link);
    const popup = document.createElement('dialog');
    popup.className = 'photo-popup';
    popup.setAttribute('aria-label', 'Photo');
    popup.innerHTML = `<div class="photo-popup-bar"><span aria-live="polite"></span><button type="button" data-photo-close autofocus aria-label="Close photo">${ICONS.remove}</button></div>
      <div class="photo-popup-stage"><img alt=""><p role="status"></p></div>
      ${links.length > 1 ? '<div class="photo-popup-nav"><button type="button" data-photo-step="-1">Previous</button><button type="button" data-photo-step="1">Next</button></div>' : ''}`;
    const image = popup.querySelector('img'), status = popup.querySelector('[role=status]'), stage = popup.querySelector('.photo-popup-stage');
    const show = () => {
      popup.classList.remove('is-zoomed');
      image.hidden = true; status.hidden = false; status.textContent = 'Loading photo…';
      image.alt = links[index].querySelector('img').alt;
      image.src = links[index].getAttribute('href');
      popup.querySelector('.photo-popup-bar span').textContent = links.length > 1 ? `${index + 1} of ${links.length}` : '';
      popup.querySelectorAll('[data-photo-step]').forEach(b => { b.disabled = !links[index + Number(b.dataset.photoStep)]; });
    };
    const step = by => { if (links[index + by]) { index += by; show(); } };
    const close = () => popup.close();
    image.onload = () => { image.hidden = false; status.hidden = true; };
    image.onerror = () => { status.textContent = 'This photo could not be loaded. Close it and try again.'; };
    popup.addEventListener('click', event => {
      const move = event.target.closest('[data-photo-step]');
      if (move) return step(Number(move.dataset.photoStep));
      if (event.target === image) {
        /* Tap to zoom in on that spot; tap again to fit. */
        const box = image.getBoundingClientRect(), x = (event.clientX - box.left) / box.width, y = (event.clientY - box.top) / box.height;
        if (popup.classList.toggle('is-zoomed')) {
          stage.scrollLeft = x * stage.scrollWidth - stage.clientWidth / 2;
          stage.scrollTop = y * stage.scrollHeight - stage.clientHeight / 2;
        }
        return;
      }
      if (event.target === popup || event.target.closest('[data-photo-close]')) close();
    });
    popup.addEventListener('keydown', event => {
      event.stopPropagation(); /* Escape closes the photo, not the red tag behind it. */
      if (event.key === 'ArrowLeft') step(-1);
      if (event.key === 'ArrowRight') step(1);
    });
    window.addEventListener('hashchange', close);
    popup.addEventListener('close', () => { window.removeEventListener('hashchange', close); popup.remove(); }, {once: true});
    document.body.append(popup);
    show();
    popup.showModal();
  }

  document.addEventListener('click', event => {
    if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const link = photoLink(event.target);
    if (link) { event.preventDefault(); view(link); }
  });

  return {mount, gallery, shrink, MAX_PHOTOS};
})();
