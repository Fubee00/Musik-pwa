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
const toast = (msg, ok) => {
  const t = Object.assign(document.createElement('div'), { className: 'toast' + (ok ? ' ok' : ''), textContent: msg });
  document.body.append(t); setTimeout(() => t.remove(), 4000);
};
const icon = (id, cls = '') => `<svg class="ic ${cls}"><use href="#i-${id}"/></svg>`;

let queue = [], qi = -1, current = null, lyrics = [], lyricIdx = -1, preparing = 0;
let libCache = [], sortMode = 'az';
let radioOn = false, radioBusy = false;
try { radioOn = localStorage.getItem('gb_radio') === '1'; } catch (e) {}
const post = (url, body) => api(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), keepalive: true });

/* ---------- Tabs ---------- */
document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => {
  document.querySelectorAll('#tabs button,.tab').forEach(e => e.classList.remove('active'));
  b.classList.add('active'); $('#tab-' + b.dataset.tab).classList.add('active');
  closeSheet();
  if (b.dataset.tab === 'discover' && !$('#discover-view .back')) loadDiscover();   // On Repeat aktuell halten (Album-Ansicht bleibt)
  if (b.dataset.tab === 'library') loadLibrary();
  scrollTo(0, 0);
});

/* ---------- Lokal-/Like-Status ---------- */
const keyOf = t => `${(t.artist || '').trim().toLowerCase()}|${(t.title || '').trim().toLowerCase()}`;
let localKeys = new Set(), likedKeys = new Set();
const isLocal = t => !!t.stream_url || localKeys.has(keyOf(t));
function applyLibrary(tracks) {
  libCache = tracks; localKeys = new Set(tracks.map(keyOf));
  likedKeys = new Set(tracks.filter(t => t.liked).map(keyOf));
  updateLikeUI();
}
async function refreshLocal() {
  try { applyLibrary((await api('/api/library')).tracks); } catch (e) { /* offline: egal */ }
}
const okBadge = cls => `<span class="ok ${cls}" title="Lokal gespeichert">${icon('check')}</span>`;

/* ---------- Render-Helfer ---------- */
const trackRow = (t, i, extra) => {
  const img = t.cover_small || t.cover_url || t.cover;
  const playing = current && current.title === t.title && current.artist === t.artist;
  return `<div class="item${playing ? ' playing' : ''}" data-i="${i}">
  ${img ? `<img loading="lazy" src="${esc(img)}" alt="">` : `<div class="ph">${icon('note')}</div>`}
  <div class="m"><div class="t">${esc(t.title)}</div><div class="a">${esc(t.artist)}${t.album ? ' · ' + esc(t.album) : ''}</div></div>
  <div class="d">${isLocal(t) ? okBadge('sm') : ''}${extra ? `<span class="plays">${extra}</span>` : (t.duration ? fmt(t.duration) : '')}</div></div>`;
};
function bindList(el, tracks) {
  el.onclick = e => { const r = e.target.closest('.item'); if (r) play(tracks, +r.dataset.i); };
}
const greeting = () => { const h = new Date().getHours(); return h < 11 ? 'Guten Morgen' : h < 18 ? 'Guten Tag' : 'Guten Abend'; };

/* ---------- Start / Entdecken ---------- */
let discoverCache = null;
const cardImg = (url, badge) => `<div class="cv"><img loading="lazy" src="${esc(url)}" alt="">${badge ? okBadge('') : ''}</div>`;
const albumCard = a => `<div class="card" data-id="${a.id}">${cardImg(a.cover_small || a.cover_url)}<div class="t">${esc(a.title)}</div><div class="a">${esc(a.artist)}</div></div>`;
async function loadDiscover() {
  const v = $('#discover-view');
  v.innerHTML = '<div class="empty">Lade…</div>';
  try {
    const [d, , stats] = await Promise.all([discoverCache || api('/api/discover'), refreshLocal(), api('/api/stats').catch(() => null)]);
    discoverCache = d;
    const rep = (stats?.on_repeat || []).slice(0, 4);
    const quick = rep.concat(d.charts.filter(c => !rep.some(r => keyOf(r) === keyOf(c)))).slice(0, 4);
    v.innerHTML = `<h1>${greeting()}</h1>
      <div class="qlabel">${rep.length ? 'On Repeat' : 'Gerade beliebt'}</div>
      <div class="quick" id="quick">${quick.map((t, i) => `<div class="q" data-i="${i}"><img src="${esc(t.cover_small || t.cover_url)}" alt=""><span>${esc(t.title)}</span>${isLocal(t) ? okBadge('sm') : ''}</div>`).join('')}</div>
      <h2>Neuerscheinungen</h2>
      <div class="hscroll" id="rel">${d.releases.map(albumCard).join('')}</div>
      <h2>Charts</h2>
      <div class="hscroll" id="chart">${d.charts.map((t, i) => `<div class="card" data-i="${i}">${cardImg(t.cover_small || t.cover_url, isLocal(t))}<div class="t">${esc(t.title)}</div><div class="a">${esc(t.artist)}</div></div>`).join('')}</div>`;
    $('#rel').onclick = e => { const c = e.target.closest('.card'); if (c) openAlbum(c.dataset.id); };
    $('#chart').onclick = e => { const c = e.target.closest('.card'); if (c) play(d.charts, +c.dataset.i); };
    $('#quick').onclick = e => { const c = e.target.closest('.q'); if (c) play(quick, +c.dataset.i); };
  } catch (e) {
    v.innerHTML = `<div class="empty">Deezer nicht erreichbar:<br>${esc(e.message)}<br><button class="retry" id="retry">Nochmal versuchen</button></div>`;
    $('#retry').onclick = loadDiscover;
  }
}
async function openAlbum(id, view = $('#discover-view'), back = loadDiscover) {
  view.innerHTML = '<div class="empty">Lade…</div>';
  try {
    const a = await api('/api/album/' + id);
    view.innerHTML = `<button class="back">${icon('back')} Zurück</button>
      <div class="album-head"><img src="${esc(a.cover_url)}" alt=""><div><h1>${esc(a.title)}</h1><div class="sub">${esc(a.artist)}${a.year ? ' · ' + a.year : ''}</div></div></div>
      <div class="list" id="album-list">${a.tracks.map((t, i) => trackRow(t, i)).join('')}</div>`;
    view.querySelector('.back').onclick = back;
    bindList(view.querySelector('#album-list'), a.tracks);
  } catch (e) { toast(e.message); back(); }
}

/* ---------- Suche ---------- */
let st, lastQ = '';
async function runSearch(q) {
  const out = $('#search-results');
  try {
    const [{ results, albums }] = await Promise.all([api('/api/search?q=' + encodeURIComponent(q)), refreshLocal()]);
    if (q !== lastQ) return;
    out.innerHTML = (albums?.length ? `<h2>Alben</h2><div class="hscroll" id="sr-albums">${albums.map(albumCard).join('')}</div>` : '')
      + (results.length ? `<h2>Songs</h2><div class="list" id="sr-list">${results.map((t, i) => trackRow(t, i)).join('')}</div>` : '')
      || '<div class="empty">Nichts gefunden</div>';
    if (results.length) bindList($('#sr-list'), results);
    $('#sr-albums') && ($('#sr-albums').onclick = e => { const c = e.target.closest('.card'); if (c) openAlbum(c.dataset.id, out, () => runSearch(q)); });
  } catch (err) { toast(err.message); }
}
$('#search-input').oninput = e => {
  clearTimeout(st);
  lastQ = e.target.value.trim();
  if (!lastQ) { $('#search-results').innerHTML = ''; return; }
  st = setTimeout(() => runSearch(lastQ), 350);
};

/* ---------- Bibliothek ---------- */
async function loadLibrary() {
  try { applyLibrary((await api('/api/library')).tracks); renderLib(); } catch (e) { toast(e.message); }
}
function visibleLib() {
  const q = $('#lib-filter').value.toLowerCase();
  const l = libCache.filter(t => `${t.title} ${t.artist} ${t.album}`.toLowerCase().includes(q));
  const by = {
    az: (a, b) => a.artist.localeCompare(b.artist) || a.title.localeCompare(b.title),
    plays: (a, b) => (b.play_count || 0) - (a.play_count || 0),
    new: (a, b) => (b.created_at || 0) - (a.created_at || 0),
  }[sortMode];
  return l.sort(by);
}
function renderLib() {
  const list = visibleLib();
  $('#lib-list').innerHTML = list.length ? list.map((t, i) => trackRow(t, i)).join('') : '<div class="empty">Keine lokalen Tracks.<br>Leg Musik in ./songs/ (auch Unterordner) und tippe im Menü auf „Bibliothek synchronisieren“.</div>';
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
  finalizeListen('switch');                      // vorherigen Track bewerten (Skip/Complete)
  const mine = ++preparing;
  current = t;
  updateUI(t);
  let url = t.stream_url;
  if (!url) {
    $('#loading').hidden = false;
    try {
      const r = await api('/api/tracks/prepare', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: t.title, artist: t.artist, album: t.album || '', cover_url: t.cover_url || '', deezer_id: t.deezer_id || null, artist_id: t.artist_id || null }) });
      if (mine !== preparing) return;            // inzwischen anderer Track gewählt
      if (r.status !== 'ready') { toast(r.message || 'Track nicht verfügbar'); $('#loading').hidden = true; return; }
      url = t.stream_url = r.stream_url; t.track_id = t.localId = r.track_id || r.id; localKeys.add(keyOf(t));
    } catch (e) { if (mine === preparing) { toast(e.message); $('#loading').hidden = true; } return; }
    $('#loading').hidden = true;
  }
  audio.src = url;
  try { await audio.play(); } catch (e) { /* Autoplay-Block */ }
  loadLyrics(t);
  maybeFillRadio();
}
function updateUI(t) {
  const art = t.cover_url || t.cover || BLANK;
  $('#player').hidden = false;
  $('#p-title').textContent = $('#f-title').textContent = t.title;
  $('#p-artist').textContent = $('#f-artist').textContent = t.artist;
  $('#p-cover').src = $('#f-cover').src = art;
  document.title = `${t.title} · ${t.artist}`;
  updateLikeUI();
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
  if (!audio.paused) { if (!listen) startListen(); else listen.last = audio.currentTime; }
  setPlayIcon(audio.paused);
  document.body.classList.toggle('playing', !audio.paused);
  if ('mediaSession' in navigator) navigator.mediaSession.playbackState = audio.paused ? 'paused' : 'playing';
};
let seeking = false;
audio.onended = () => { finalizeListen('ended'); next(); };
audio.onseeked = () => { if (listen) listen.last = audio.currentTime; };
audio.ontimeupdate = () => {
  const d = audio.duration || 0;
  $('#f-cur').textContent = fmt(audio.currentTime); $('#f-dur').textContent = fmt(d);
  const pct = d ? audio.currentTime / d * 100 : 0;
  $('#p-prog').style.width = pct + '%';
  if (!seeking) { const s = $('#f-seek'); s.value = pct * 10; s.style.setProperty('--v', pct + '%'); }
  if (listen && !audio.paused) {                  // echte Hörzeit sammeln (Spulen zählt nicht)
    const dlt = audio.currentTime - listen.last;
    if (dlt > 0 && dlt < 2) listen.acc += dlt;
    listen.last = audio.currentTime;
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

/* ---------- Feedback / Lern-Logik ---------- */
let listen = null;
function startListen() {
  if (!current || !(current.track_id || current.localId)) return;
  listen = { t: current, acc: 0, last: audio.currentTime, dur: audio.duration || current.duration || 0 };
}
function finalizeListen(reason) {
  const L = listen; listen = null;
  if (!L) return;
  const dur = L.dur || audio.duration || 0, secs = Math.round(L.acc * 10) / 10;
  let ev = null;
  if (dur && secs / dur >= 0.7) ev = 'complete';
  else if (reason === 'switch' && secs < 20) ev = 'skip';
  else if (secs >= 1) ev = 'partial';
  if (!ev) return;
  post('/api/feedback', { track_id: L.t.track_id || L.t.localId, artist: L.t.artist, title: L.t.title, seconds_listened: secs, event: ev }).catch(() => {});
}
addEventListener('pagehide', () => finalizeListen('unload'));

/* Like */
function updateLikeUI() {
  const on = !!current && likedKeys.has(keyOf(current)), b = $('#f-like');
  b.setAttribute('aria-pressed', on);
  b.querySelector('use').setAttribute('href', on ? '#i-heart-f' : '#i-heart');
}
$('#f-like').onclick = async () => {
  const t = current; if (!t) return;
  if (!(t.track_id || t.localId)) return toast('Track wird noch vorbereitet.');
  const k = keyOf(t), was = likedKeys.has(k);
  was ? likedKeys.delete(k) : likedKeys.add(k); updateLikeUI();
  try { await post('/api/feedback', { track_id: t.track_id || t.localId, artist: t.artist, title: t.title, event: was ? 'unlike' : 'like' }); }
  catch (e) { was ? likedKeys.add(k) : likedKeys.delete(k); updateLikeUI(); toast(e.message); }
};

/* ---------- Smart-Radio (Autoplay) ---------- */
async function fillRadio(seed) {
  if (radioBusy) return;
  radioBusy = true;
  try {
    const p = new URLSearchParams({ artist: seed.artist, title: seed.title, limit: 15 });
    if (seed.artist_id) p.set('artist_id', seed.artist_id);
    const { tracks } = await api('/api/similar?' + p);
    const have = new Set(queue.map(keyOf)), add = tracks.filter(t => !have.has(keyOf(t)));
    if (add.length) { queue = queue.concat(add); origQueue = origQueue.concat(add); }
  } catch (e) { /* Radio ist optional */ } finally { radioBusy = false; }
}
function maybeFillRadio() { if (radioOn && current && qi >= queue.length - 2) fillRadio(current); }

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

/* ---------- Menü & Unterseiten ---------- */
const drawer = $('#drawer'), sheet = $('#sheet');
const openDrawer = () => { drawer.hidden = false; }, closeDrawer = () => { drawer.hidden = true; };
$('#menu-btn').onclick = openDrawer; $('#drawer-close').onclick = closeDrawer; $('#drawer-scrim').onclick = closeDrawer;
function openSheet(title, render) {
  closeDrawer(); $('#sheet-title').textContent = title; sheet.hidden = false; sheet.scrollTo(0, 0);
  const body = $('#sheet-body'); body.innerHTML = ''; render(body);
}
function closeSheet() { sheet.hidden = true; }
$('#sheet-close').onclick = closeSheet;

const fmtMin = m => m >= 60 ? `${Math.floor(m / 60)} Std ${Math.round(m % 60)} Min` : m > 0 && m < 1 ? '< 1 Min' : `${Math.round(m)} Min`;
const fmtSize = (mb, gb) => gb >= 1 ? `${gb.toFixed(2).replace('.', ',')} GB` : mb < 10 ? `${mb.toFixed(1).replace('.', ',')} MB` : `${Math.round(mb)} MB`;
$('#m-stats').onclick = () => openSheet('Stats & Wrapped', async body => {
  body.innerHTML = '<div class="empty">Lade…</div>';
  try {
    const s = await api('/api/stats');
    const list = (id, items, extraFn) => items.length ? `<div class="list" id="${id}">${items.map((t, i) => trackRow(t, i, extraFn(t))).join('')}</div>` : '<div class="empty">Noch nichts gehört.</div>';
    body.innerHTML = `
      <div class="tiles">
        <div class="tile"><b>${fmtMin(s.total_minutes)}</b><span>Gehört gesamt</span></div>
        <div class="tile"><b>${fmtMin(s.minutes_30d)}</b><span>Letzte 30 Tage</span></div>
        <div class="tile"><b>${s.total_tracks_offline}</b><span>Tracks offline</span></div>
        <div class="tile"><b>${fmtSize(s.storage_mb, s.storage_gb)}</b><span>Speicher belegt</span></div>
      </div>
      <h2>Top Artists</h2>
      ${s.top_artists.length ? `<div class="bars">${s.top_artists.map(a => `<div class="bar"><div class="bl"><span>${esc(a.artist)}</span><span>${a.plays}× · ${fmtMin(a.minutes)}</span></div><div class="bt"><i style="width:${Math.max(4, a.share * 100)}%"></i></div></div>`).join('')}</div>` : '<div class="empty">Noch nichts gehört.</div>'}
      <h2>On Repeat · 30 Tage</h2>
      ${list('st-rep', s.on_repeat, t => `${t.plays_30d}×`)}
      <h2>Top 10 Tracks</h2>
      ${list('st-top', s.top_tracks, t => `${t.play_count}×`)}`;
    if (s.on_repeat.length) bindList($('#st-rep'), s.on_repeat);
    if (s.top_tracks.length) bindList($('#st-top'), s.top_tracks);
  } catch (e) { body.innerHTML = `<div class="note err">Stats nicht verfügbar: ${esc(e.message)}</div>`; }
});

$('#m-ai').onclick = () => openSheet('KI-Mix', body => {
  body.innerHTML = `
    <label class="field-l" for="ai-prompt">Was soll laufen?</label>
    <textarea id="ai-prompt" placeholder="z. B. Chilliger Deutschrap für abends"></textarea>
    <div class="switch-row"><span>Meinen Musikgeschmack einbeziehen</span><button id="ai-taste" class="switch" role="switch" aria-checked="true" aria-label="Musikgeschmack einbeziehen"><i></i></button></div>
    <button class="cta" id="ai-go">Mix erstellen</button>
    <div id="ai-out"></div>`;
  const taste = $('#ai-taste');
  taste.onclick = () => taste.setAttribute('aria-checked', taste.getAttribute('aria-checked') !== 'true');
  $('#ai-go').onclick = async () => {
    const prompt = $('#ai-prompt').value.trim(), out = $('#ai-out'), go = $('#ai-go');
    if (prompt.length < 2) return toast('Beschreibe kurz, was du hören willst.');
    go.disabled = true; go.textContent = 'KI mixt…'; out.innerHTML = '<div class="note"><span class="spinner"></span> Die KI stellt deine Playlist zusammen…</div>';
    try {
      const r = await post('/api/ai-playlist', { prompt, use_my_taste: taste.getAttribute('aria-checked') === 'true' });
      await refreshLocal();
      out.innerHTML = r.tracks.length
        ? `<h2>${esc(prompt)}</h2><button class="cta ghost" id="ai-play">Alle abspielen</button><div class="list" id="ai-list">${r.tracks.map((t, i) => trackRow(t, i)).join('')}</div>${r.unresolved.length ? `<div class="note">${r.unresolved.length} ${r.unresolved.length === 1 ? 'Vorschlag' : 'Vorschläge'} fand Deezer nicht.</div>` : ''}`
        : '<div class="note err">Die KI hat nichts Passendes geliefert. Versuch es anders zu formulieren.</div>';
      if (r.tracks.length) { bindList($('#ai-list'), r.tracks); $('#ai-play').onclick = () => play(r.tracks, 0); }
    } catch (e) { out.innerHTML = `<div class="note err">${esc(e.message)}</div>`; }
    finally { go.disabled = false; go.textContent = 'Mix erstellen'; }
  };
});

const setRadio = on => {
  radioOn = on; try { localStorage.setItem('gb_radio', on ? '1' : '0'); } catch (e) {}
  $('#m-radio').setAttribute('aria-checked', on);
  if (on) maybeFillRadio();
};
setRadio(radioOn);
$('#m-radio-row').onclick = () => setRadio(!radioOn);

$('#m-sync').onclick = async () => {
  const el = $('#m-sync-t'); el.textContent = 'Scanne…';
  try {
    const r = await api('/api/library/scan', { method: 'POST' });
    closeDrawer();
    if (r.status === 'ok') toast(`${r.added} neu · ${r.updated} aktualisiert · ${r.missing} fehlen · ${r.total} gesamt`, true);
    else toast(r.message || 'Scan nicht möglich');
    await loadLibrary();
  } catch (e) { toast(e.message); }
  finally { el.textContent = 'Bibliothek synchronisieren'; }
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
