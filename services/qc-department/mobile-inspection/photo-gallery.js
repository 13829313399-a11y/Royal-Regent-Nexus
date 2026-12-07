// Native scrolling moves each preview and its annotation layer together.
function mountPhotoGallery(track, photos, selected, onSelect) {
  const loop = photos.length > 1;
  const sequence = loop ? [photos.at(-1), ...photos, photos[0]] : photos;
  const sources = new Map(), urls = [], pending = new AbortController();
  let slot = selected + Number(loop), settleTimer;

  function source(photo) {
    if (!sources.has(photo.id)) {
      const blob = photo.blob || fetch(photo.url, {signal:pending.signal}).then(response => {
        if (!response.ok) throw Error(String(response.status));
        return response.blob();
      });
      sources.set(photo.id, Promise.resolve(blob).then(data => {
        if (pending.signal.aborted) return '';
        const url = URL.createObjectURL(data);
        urls.push(url);
        return url;
      }).catch(error => { sources.delete(photo.id); throw error; }));
    }
    return sources.get(photo.id);
  }
  function load(slide, photo) {
    if (slide.firstChild) return;
    const frame = document.createElement('div');
    frame.className = 'photo-markup-image';
    frame.innerHTML = '<img class="photo-preview" alt="验货照片" draggable="false"><svg aria-hidden="true"></svg>';
    const image = frame.firstChild, marks = frame.lastChild;
    slide.append(frame);
    function failed() {
      if (!frame.isConnected || pending.signal.aborted) return;
      const retry = document.createElement('button');
      retry.textContent = '照片未加载，点此重试';
      retry.onclick = () => { slide.replaceChildren(); load(slide, photo); };
      frame.replaceWith(retry);
    }
    image.onload = () => {
      const w = image.naturalWidth, h = image.naturalHeight;
      frame.style.setProperty('--natural-width', w+'px');
      frame.style.setProperty('--ratio', w/h);
      marks.setAttribute('viewBox', `0 0 ${w} ${h}`);
      window.QcPhotoShapes?.paint(marks,w,h,photo.annotations || []);
    };
    image.onerror = () => { sources.delete(photo.id); failed(); };
    source(photo).then(url => { if (frame.isConnected && url) image.src = url; }, failed);
  }
  const slides = sequence.map(() => {
    const slide = document.createElement('div');
    slide.className = 'gallery-slide';
    track.append(slide);
    return slide;
  });
  function select(position) {
    slot = position;
    const index = (slot - Number(loop) + photos.length) % photos.length;
    onSelect(index);
    // Include matching end caps before wrapping, so both sides of the seam
    // already contain the decoded photo and its marks.
    const nearby = new Set([index,(index+1)%photos.length,(index+photos.length-1)%photos.length]
      .map(i=>photos[i].id));
    load(slides[slot],sequence[slot]);
    for (const [i,slide] of slides.entries()) {
      slide.setAttribute('aria-hidden', String(i !== slot));
      // Keep the current and adjacent decoded images. Compressed previews stay
      // available until close, so even a long trip back needs no second GET.
      if (nearby.has(sequence[i].id)) load(slide,sequence[i]);
      else if (Math.abs(i-slot)>2) slide.replaceChildren();
    }
  }
  function snapLoop() {
    if (!loop || Math.abs(track.scrollLeft-slot*track.clientWidth)>1) return;
    const canonical = slot===0 ? photos.length : slot===slides.length-1 ? 1 : slot;
    if (canonical !== slot) {
      select(canonical);
      track.scrollLeft = slot*track.clientWidth;
    }
  }
  select(slot);
  track.scrollLeft = slot*track.clientWidth;
  track.onscroll = () => {
    if (!track.clientWidth) return;
    const next = Math.max(0,Math.min(slides.length-1,Math.round(track.scrollLeft/track.clientWidth)));
    if (slot !== next) select(next);
    clearTimeout(settleTimer);
    settleTimer = setTimeout(snapLoop,140);
  };
  track.onscrollend = snapLoop;
  return {
    turn(step) {
      snapLoop();
      track.scrollTo({left:(slot+step)*track.clientWidth,
        behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
    },
    destroy() {
      clearTimeout(settleTimer);
      track.onscroll = track.onscrollend = null;
      pending.abort();
      for (const url of urls) URL.revokeObjectURL(url);
      track.replaceChildren();
    }
  };
}
