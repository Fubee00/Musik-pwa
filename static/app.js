const $ = s => document.querySelector(s);
const audio = $('#audio');
const BLANK = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = s => { s = Math.max(0, Math.floor(s || 0)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
const api = async (url, opt) => {
  const r = await fetch(url, opt);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
};
const toast = msg => {
  const t = Object.assign(document.createElement('div'), { className: 'toast', textContent: msg });
  document.body.append(t); setTimeout(() => t.remove(), 4000);
};
const icon = (id, cls = '') => `<svg class="ic ${cls}"><use href="#i-${id}"/></svg>`;

let queue = [], qi = -1, current = null, lyrics = [], lyricIdx = -1, preparing = 0;
let libCache = [], sortMode = 'az';

/* ---------- Tabs ---------- */
document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('#tabs button,.tab').forEach(e => e.classList.remove('active'));
  b.classList.add('active'); $('#tab-' + b.dataset.tab).classList.add('active');
  if (b.dataset.tab === 'library') loadLibrary();
  scrollTo(0, 0);
});

/* ---------- Lokal-Status ---------- */
const keyOf = t => `${(t.artist || '').toLowerCase()}|${(t.title || '').toLowerCase()}`;
let localKeys = new Set();
const isLocal = t => !!t.stream_url || localKeys.has(keyOf(t));
async function refreshLocal() {
  try { localKeys = new Set((await api('/api/library')).tracks.map(keyOf)); } catch (e) { /* offline: egal */ }
}
const okBadge = cls => `<span class="ok ${cls}" title="Lokal gespeichert">${icon('check')}</span>`;

/* ---------- Render-Helfer ---------- */
const trackRow = (t, i) => {
  const img = t.cover_small || t.cover_url || t.cover;
  const playing = current && current.title === t.title && current.artist === t.artist;
  return `<div class="item${playing ? ' playing' : ''}" data-i="${i}">
  ${img ? `<img loading="lazy" src="${esc(img)}" alt="">` : `<div class="ph">${icon('note')}</div>`}
  <div class="m"><div class="t">${esc(t.title)}</div><div class="a">${esc(t.artist)}${t.album ? ' · ' + esc(t.album) : ''}</div></div>
  <div class="d">${isLocal(t) ? okBadge('sm') : ''}${t.duration ? fmt(t.duration) : ''}</div></div>`;
};
function bindList(el, tracks) {
  el.onclick = e => { const r = e.target.closest('.item'); if (r) play(tracks, +r.dataset.i); };
}
const greeting = () => { const h = new Date().getHours(); return h < 11 ? 'Guten Morgen' : h < 18 ? 'Guten Tag' : 'Guten Abend'; };

/* ---------- Start / Entdecken ---------- */
let discoverCache = null;
const cardImg = (url, badge) => `<div class="cv"><img loading="lazy" src="${esc(url)}" alt="">${badge ? okBadge('') : ''}</div>`;
async function loadDiscover() {
  const v = $('#discover-view');
  v.innerHTML = '<div class="empty">Lade…</div>';
  try {
    const [d] = await Promise.all([discoverCache || api('/api/discover'), refreshLocal()]);
    discoverCache = d;
    v.innerHTML = `<h1>${greeting()}</h1>
      <div class="quick" id="quick">${d.charts.slice(0, 6).map((t, i) => `<div class="q" data-i="${i}"><img src="${esc(t.cover_small || t.cover_url)}" alt=""><span>${esc(t.title)}</span>${isLocal(t) ? okBadge('sm') : ''}</div>`).join('')}</div>
      <h2>Neuerscheinungen</h2>
      <div class="hscroll" id="rel">${d.releases.map(a => `<div class="card" data-id="${a.id}">${cardImg(a.cover_small || a.cover_url)}<div class="t">${esc(a.title)}</div><div class="a">${esc(a.artist)}</div></div>`).join('')}</div>
      <h2>Charts</h2>
      <div class="hscroll" id="chart">${d.charts.map((t, i) => `<div class="card" data-i="${i}">${cardImg(t.cover_small || t.cover_url, isLocal(t))}<div class="t">${esc(t.title)}</div><div class="a">${esc(t.artist)}</div></div>`).join('')}</div>`;
    $('#rel').onclick = e => { const c = e.target.closest('.card'); if (c) openAlbum(c.dataset.id); };
    $('#chart').onclick = e => { const c = e.target.closest('.card'); if (c) play(d.charts, +c.dataset.i); };
    $('#quick').onclick = e => { const c = e.target.closest('.q'); if (c) play(d.charts, +c.dataset.i); };
  } catch (e) {
    v.innerHTML = `<div class="empty">Deezer nicht erreichbar:<br>${esc(e.message)}<br><button class="retry" id="retry">Nochmal versuchen</button></div>`;
    $('#retry').onclick = loadDiscover;
  }
}
async function openAlbum(id) {
  const v = $('#discover-view');
  v.innerHTML = '<div class="empty">Lade…</div>';
  try {
    const a = await api('/api/album/' + id);
    v.innerHTML = `<button class="back">${icon('back')} Zurück</button>
      <div class="album-head"><img src="${esc(a.cover_url)}" alt=""><div><h1>${esc(a.title)}</h1><div class="sub">${esc(a.artist)}${a.year ? ' · ' + a.year : ''}</div></div></div>
      <div class="list" id="album-list">${a.tracks.map(trackRow).join('')}</div>`;
    v.querySelector('.back').onclick = loadDiscover;
    bindList($('#album-list'), a.tracks);
  } catch (e) { toast(e.message); loadDiscover(); }
}

/* ---------- Suche ---------- */
let st;
$('#search-input').oninput = e => {
  clearTimeout(st);
  const q = e.target.value.trim();
  if (!q) { $('#search-results').innerHTML = ''; return; }
  st = setTimeout(async () => {
    try {
      const [{ results }] = await Promise.all([api('/api/search?q=' + encodeURIComponent(q)), refreshLocal()]);
      $('#search-results').innerHTML = results.length ? results.map(trackRow).join('') : '<div class="empty">Nichts gefunden</div>';
      bindList($('#search-results'), results);
    } catch (err) { toast(err.message); }
  }, 350);
};

/* ---------- Bibliothek ---------- */
async function loadLibrary() {
  try { libCache = (await api('/api/library')).tracks; localKeys = new Set(libCache.map(keyOf)); renderLib(); } catch (e) { toast(e.message); }
}
function visibleLib() {
  const q = $('#lib-filter').value.toLowerCase();
  const l = libCache.filter(t => `${t.title} ${t.artist} ${t.album}`.toLowerCase().includes(q));
  const by = {
    az: (a, b) => a.artist.localeCompare(b.artist) || a.title.localeCompare(b.title),
    plays: (a, b) => (b.play_count || 0) - (a.play_count || 0),
    new: (a, b) => libCache.indexOf(b) - libCache.indexOf(a),
  }[sortMode];
  return l.sort(by);
}
function renderLib() {
  const list = visibleLib();
  $('#lib-list').innerHTML = list.length ? list.map(trackRow).join('') : '<div class="empty">Keine lokalen Tracks.<br>Leg MP3s in ./songs/ oder spiel etwas aus Start/Suche ab.</div>';
  bindList($('#lib-list'), list);
}
$('#lib-filter').oninput = renderLib;
$('#sort-chips').onclick = e => {
  const c = e.target.closest('.chip'); if (!c) return;
  document.querySelectorAll('#sort-chips .chip').forEach(x => x.classList.toggle('active', x === c));
  sortMode = c.dataset.sort; renderLib();
};
$('#shuffle-btn').onclick = () => {
  const l = visibleLib(); if (!l.length) return;
  play(l.sort(() => Math.random() - .5), 0);
};
$('#play-all-btn').onclick = () => { const l = visibleLib(); if (l.length) play(l, 0); };

/* ---------- Player ---------- */
const setPlayIcon = paused => document.querySelectorAll('#p-play use,#f-play use')
  .forEach(u => u.setAttribute('href', paused ? '#i-play' : '#i-pause'));

let shuffleOn = false, origQueue = [];
const shuffled = a => { const r = a.slice(); for (let i = r.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [r[i], r[j]] = [r[j], r[i]]; } return r; };
async function play(tracks, i) {
  if (tracks !== queue) {                       // neue Liste vom Nutzer gewählt
    origQueue = tracks;
    if (shuffleOn) { const t = tracks[i]; tracks = [t, ...shuffled(tracks.filter((_, k) => k !== i))]; i = 0; }
  }
  queue = tracks; qi = i;
  const t = tracks[i];
  const mine = ++preparing;
  current = t;
  updateUI(t);
  let url = t.stream_url;
  if (!url) {
    $('#loading').hidden = false;
    try {
      const r = await api('/api/tracks/prepare', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: t.title, artist: t.artist, album: t.album || '', cover_url: t.cover_url || '' }) });
      if (mine !== preparing) return;            // inzwischen anderer Track gewählt
      if (r.status !== 'ready') { toast(r.message || 'Track nicht verfügbar'); $('#loading').hidden = true; return; }
      url = t.stream_url = r.stream_url; t.localId = r.id; localKeys.add(keyOf(t));
    } catch (e) { if (mine === preparing) { toast(e.message); $('#loading').hidden = true; } return; }
    $('#loading').hidden = true;
  }
  audio.src = url;
  try { await audio.play(); } catch (e) { /* Autoplay-Block */ }
  loadLyrics(t);
}
function updateUI(t) {
  const art = t.cover_url || t.cover || BLANK;
  $('#player').hidden = false;
  $('#p-title').textContent = $('#f-title').textContent = t.title;
  $('#p-artist').textContent = $('#f-artist').textContent = t.artist;
  $('#p-cover').src = $('#f-cover').src = art;
  document.title = `${t.title} · ${t.artist}`;
  document.querySelectorAll('.item').forEach(el => el.classList.remove('playing'));
  if ('mediaSession' in navigator) {
    const a = t.cover_url || t.cover;
    navigator.mediaSession.metadata = new MediaMetadata({ title: t.title, artist: t.artist, album: t.album || '',
      artwork: a ? [{ src: new URL(a, location.href).href, sizes: '512x512' }] : [] });
  }
}
const next = () => { if (qi + 1 < queue.length) play(queue, qi + 1); };
const prev = () => { if (audio.currentTime > 3 || qi <= 0) audio.currentTime = 0; else play(queue, qi - 1); };
const toggle = () => audio.paused ? audio.play() : audio.pause();
$('#f-next').onclick = next; $('#f-prev').onclick = prev;
$('#p-next').onclick = e => { e.stopPropagation(); next(); };
$('#f-play').onclick = toggle;
$('#p-play').onclick = e => { e.stopPropagation(); toggle(); };
audio.onplay = audio.onpause = () => {
  setPlayIcon(audio.paused);
  document.body.classList.toggle('playing', !audio.paused);
  if ('mediaSession' in navigator) navigator.mediaSession.playbackState = audio.paused ? 'paused' : 'playing';
};
let counted = false, seeking = false;
audio.onloadstart = () => counted = false;
audio.onended = next;
audio.ontimeupdate = () => {
  const d = audio.duration || 0;
  $('#f-cur').textContent = fmt(audio.currentTime); $('#f-dur').textContent = fmt(d);
  const pct = d ? audio.currentTime / d * 100 : 0;
  $('#p-prog').style.width = pct + '%';
  if (!seeking) { const s = $('#f-seek'); s.value = pct * 10; s.style.setProperty('--v', pct + '%'); }
  if (!counted && audio.currentTime > 30 && current?.stream_url) {      // zählt als "gespielt"
    counted = true;
    const id = current.id && current.filename ? current.id : current.localId;
    if (id) fetch(`/api/tracks/${id}/played`, { method: 'POST' }).catch(() => {});
  }
  highlightLyric();
  if ('mediaSession' in navigator && d && navigator.mediaSession.setPositionState)
    try { navigator.mediaSession.setPositionState({ duration: d, position: audio.currentTime, playbackRate: audio.playbackRate }); } catch (e) {}
};
$('#f-seek').oninput = e => {
  seeking = true; e.target.style.setProperty('--v', e.target.value / 10 + '%');
  $('#f-cur').textContent = fmt(e.target.value / 1000 * (audio.duration || 0));
};
$('#f-seek').onchange = e => { if (audio.duration) audio.currentTime = e.target.value / 1000 * audio.duration; seeking = false; };
if ('mediaSession' in navigator) {
  const ms = navigator.mediaSession;
  ms.setActionHandler('play', () => audio.play());
  ms.setActionHandler('pause', () => audio.pause());
  ms.setActionHandler('previoustrack', prev);
  ms.setActionHandler('nexttrack', next);
  ms.setActionHandler('seekto', e => { audio.currentTime = e.seekTime; });
  ms.setActionHandler('seekbackward', e => { audio.currentTime -= e.seekOffset || 10; });
  ms.setActionHandler('seekforward', e => { audio.currentTime += e.seekOffset || 10; });
}

/* Pegelanzeige (rein dekorativ, bewusst ohne WebAudio -> Lockscreen-Wiedergabe bleibt stabil) */
const eq = $('#eq'), ectx = eq.getContext('2d'), BARS = 16, lvl = new Array(BARS).fill(0);
function drawEq(ts) {
  requestAnimationFrame(drawEq);
  if ($('#full').hidden) return;
  const w = eq.width, h = eq.height, bw = w / BARS, segs = 7, sh = h / segs;
  ectx.clearRect(0, 0, w, h);
  for (let i = 0; i < BARS; i++) {
    const target = audio.paused ? 0 : (0.25 + 0.75 * Math.abs(Math.sin(ts / 260 + i * 1.7) * Math.cos(ts / 410 + i * 0.6))) * (1 - i / BARS * 0.35);
    lvl[i] += (target - lvl[i]) * 0.25;
    const on = Math.round(lvl[i] * segs);
    for (let k = 0; k < segs; k++) {
      ectx.fillStyle = k < on ? (k > segs - 3 ? '#ffd23f' : k > segs - 5 ? '#ff2a9d' : '#19e6ff') : '#ffffff12';
      ectx.fillRect(i * bw + 2, h - (k + 1) * sh + 1, bw - 4, sh - 2);
    }
  }
}
requestAnimationFrame(drawEq);

/* Vollbild-Player */
$('#p-open').onclick = () => { $('#full').classList.remove('closing'); $('#full').hidden = false; highlightLyric(true); };
$('#f-close').onclick = () => {
  const f = $('#full'); f.classList.add('closing');
  setTimeout(() => { f.hidden = true; f.classList.remove('closing'); }, 220);
};
$('#f-shuffle').onclick = e => {
  shuffleOn = !shuffleOn;
  e.currentTarget.classList.toggle('on', shuffleOn); e.currentTarget.setAttribute('aria-pressed', shuffleOn);
  if (!queue.length) return;
  if (shuffleOn) { origQueue = queue; const t = queue[qi]; queue = [t, ...shuffled(queue.filter((_, k) => k !== qi))]; qi = 0; }
  else { queue = origQueue; qi = Math.max(0, queue.indexOf(current)); }
};

/* ---------- Lyrics ---------- */
async function loadLyrics(t) {
  lyrics = []; lyricIdx = -1;
  $('#lyrics-body').innerHTML = '<p>Lade Lyrics…</p>'; $('#lyrics-body').className = 'lyr';
  try {
    const p = new URLSearchParams({ artist: t.artist, title: t.title, album: t.album || '' });
    if (t.duration) p.set('duration', Math.round(t.duration));
    const d = await api('/api/lyrics?' + p);
    if (current !== t) return;
    if (d.synced.length) {
      lyrics = d.synced;
      $('#lyrics-body').innerHTML = d.synced.map((l, i) => `<p data-i="${i}">${esc(l.text) || '♪'}</p>`).join('');
    } else if (d.plain) {
      $('#lyrics-body').className = 'lyr plain';
      $('#lyrics-body').innerHTML = d.plain.split('\n').map(l => `<p>${esc(l) || '&nbsp;'}</p>`).join('');
    } else $('#lyrics-body').innerHTML = '<p>Keine Lyrics gefunden.</p>';
  } catch (e) { $('#lyrics-body').className = 'lyr plain'; $('#lyrics-body').innerHTML = `<p>Lyrics-Fehler: ${esc(e.message)}</p>`; }
}
function highlightLyric(force) {
  const f = $('#full');
  if (!lyrics.length || f.hidden || !f.classList.contains('show-lyrics')) return;
  let i = -1;
  for (let k = 0; k < lyrics.length && lyrics[k].t <= audio.currentTime + 0.2; k++) i = k;
  if (i === lyricIdx && !force) return;
  lyricIdx = i;
  const body = $('#lyrics-body');
  body.querySelector('.on')?.classList.remove('on');
  const el = body.querySelector(`[data-i="${i}"]`);
  if (el) { el.classList.add('on'); body.scrollTo({ top: el.offsetTop - body.clientHeight / 2 + el.offsetHeight / 2, behavior: force ? 'auto' : 'smooth' }); }
}
$('#lyrics-body').onclick = e => { const p = e.target.closest('[data-i]'); if (p && lyrics[p.dataset.i]) audio.currentTime = lyrics[p.dataset.i].t; };
$('#f-lyrics').onclick = e => {
  const on = $('#full').classList.toggle('show-lyrics');
  e.currentTarget.classList.toggle('on', on); e.currentTarget.setAttribute('aria-pressed', on);
  lyricIdx = -1; highlightLyric(true);
};

/* Header kompakt beim Scrollen */
addEventListener('scroll', () => document.body.classList.toggle('compact', scrollY > 24), { passive: true });

/* ---------- Android-App: Server-Adresse ändern (lange auf den Header tippen) ---------- */
if (/GhettoblasterApp/.test(navigator.userAgent)) {
  let lp;
  const brand = $('.brand');
  brand.addEventListener('touchstart', () => { lp = setTimeout(() => { location.href = 'https://localhost/?reset=1'; }, 900); }, { passive: true });
  ['touchend', 'touchmove', 'touchcancel'].forEach(ev => brand.addEventListener(ev, () => clearTimeout(lp), { passive: true }));
}

/* ---------- Start ---------- */
loadDiscover();
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
