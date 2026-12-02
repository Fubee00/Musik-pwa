#!/usr/bin/env python3
"""Baut www/demo.html: die echte App (static/) mit eingebauter Mock-API.

Läuft komplett offline im Browser/WebView: Beispieldaten, erfundene Künstler, Synth-Töne.
Wird vom Launcher der Android-App über "Überspringen" geöffnet. Nach Änderungen in static/ neu ausführen:

    python3 tools/build_demo.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"

MOCK = r'''
(() => {
const real = window.fetch.bind(window), sleep = ms => new Promise(r => setTimeout(r, ms));
const cover = (h, k) => { const a = `hsl(${h} 90% 58%)`, b = `hsl(${(h + 70) % 360} 85% 22%)`;
  const s = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="300" height="300" fill="url(#g)"/><circle cx="150" cy="${130 + k * 6}" r="62" fill="#ffd23f" opacity=".9"/><g fill="#150433"><rect y="140" width="300" height="7"/><rect y="162" width="300" height="9"/><rect y="188" width="300" height="12"/></g><rect y="215" width="300" height="85" fill="#150433" opacity=".85"/></svg>`;
  return 'data:image/svg+xml;base64,' + btoa(s); };
const DUR = 24, wavCache = {};
function wav(seed) { if (wavCache[seed]) return wavCache[seed];
  const sr = 8000, n = sr * DUR, buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf), w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); w(8, 'WAVEfmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, 'data'); v.setUint32(40, n * 2, true);
  const root = 110 * Math.pow(2, (seed * 3 % 7) / 12), arp = [0, 3, 7, 12, 7, 3, 10, 7], step = 0.18;
  for (let i = 0; i < n; i++) { const t = i / sr, st = Math.floor(t / step), ph = (t % step) / step;
    const f = root * 2 * Math.pow(2, arp[st % 8] / 12), bass = root / 2 * Math.pow(2, (Math.floor(st / 8) % 2 ? 5 : 0) / 12);
    const lead = Math.sign(Math.sin(2 * Math.PI * f * t)) * Math.exp(-ph * 3.5) * .16;
    const bs = ((bass * t) % 1 * 2 - 1) * .18, kick = ph < .12 && st % 4 === 0 ? Math.sin(2 * Math.PI * (90 - ph * 400) * t) * .35 : 0;
    const fade = Math.min(1, t * 4, (DUR - t) * 4);
    v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, (lead + bs + kick) * fade)) * 32767, true); }
  return wavCache[seed] = URL.createObjectURL(new Blob([buf], { type: 'audio/wav' })); }

const A = [
 { id: 1, title: 'Chrome Sunset', artist: 'Kassettenkind', h: 320, t: ['Neon Highway', 'Sonnenuntergang 84', 'Walkman Weekend'] },
 { id: 2, title: 'Midnight Arcade', artist: 'Neon Pilot', h: 190, t: ['Insert Coin', 'Laser Grid', 'Turbo Nacht', 'High Score'] },
 { id: 3, title: 'Boombox Summer', artist: 'Cassette Club', h: 30, t: ['Bass im Kofferraum', 'Dauerwelle', 'Tapedeck Baby'] },
 { id: 4, title: 'Voxel Dreams', artist: 'Vera Voxel', h: 265, t: ['Pixelregen', 'Chrom und Chili', 'Retro Reflex'] },
 { id: 5, title: 'Pausentaste', artist: 'Die Rekorder', h: 140, t: ['Aufnahme läuft', 'Radio Mitschnitt', 'Spulen'] },
 { id: 6, title: 'Grid Runner', artist: 'Neon Pilot', h: 350, t: ['Horizon', 'Perspektive', 'Vektor'] }];
let n = 0; const tracks = [];
A.forEach(a => { a.cover = cover(a.h, a.id); a.t = a.t.map(title => { const o = { id: 100 + n, deezer_id: 100 + n, title, artist: a.artist, artist_id: 1000 + a.id, album: a.title, album_id: a.id, cover_url: a.cover, cover_small: a.cover, duration: DUR, seed: ++n }; tracks.push(o); return o; }); });
const albumOf = a => ({ id: a.id, title: a.title, artist: a.artist, artist_id: 1000 + a.id, cover_url: a.cover, cover_small: a.cover });
const charts = [tracks[0], tracks[4], tracks[8], tracks[10], tracks[13], tracks[2]];

/* Lokale Bibliothek mit Start-Statistik, damit Stats & "On Repeat" gleich lebendig aussehen */
const now = Date.now() / 1000;
const seedLib = [[0, 14, 6, 1], [1, 9, 4, 0], [7, 7, 3, 1], [4, 3, 0, 0], [9, 2, 1, 0], [12, 0, 0, 0]];
const lib = seedLib.map(([ix, pc, p30, liked], k) => { const t = tracks[ix];
  return { ...t, id: 'l' + k, pc, p30, skips: k === 5 ? 3 : 0, liked, created: now - k * 3 * 86400, secs: pc * DUR, stream_url: wav(t.seed) }; });
const pub = l => ({ id: l.id, track_id: l.id, deezer_id: l.deezer_id, title: l.title, artist: l.artist, artist_id: l.artist_id, album: l.album,
  duration: DUR, cover: l.cover_url, cover_url: l.cover_url, cover_small: l.cover_url, file_path: l.artist + '/' + l.album + '/' + l.title + '.mp3',
  filename: l.title + '.mp3', play_count: l.pc, skip_count: l.skips, affinity_score: l.pc * 2 + (l.liked ? 5 : 0) - l.skips * 2,
  total_seconds_listened: l.secs, created_at: l.created, last_played_at: null, liked: !!l.liked, stream_url: l.stream_url });
const stats = () => {
  const secs = lib.reduce((s, l) => s + l.secs, 0), s30 = lib.reduce((s, l) => s + l.p30 * DUR, 0);
  const by = {}; lib.forEach(l => { (by[l.artist] ||= { artist: l.artist, plays: 0, secs: 0 }); by[l.artist].plays += l.pc; by[l.artist].secs += l.secs; });
  const arts = Object.values(by).filter(a => a.plays > 0).sort((a, b) => b.plays - a.plays).slice(0, 5), mx = Math.max(1, ...arts.map(a => a.plays));
  return { total_minutes: secs / 60, minutes_30d: s30 / 60, total_tracks_offline: lib.length, storage_bytes: lib.length * 4.3e6, storage_mb: lib.length * 4.1, storage_gb: lib.length * 4.1 / 1024,
    top_tracks: lib.filter(l => l.pc > 0).sort((a, b) => b.pc - a.pc).slice(0, 10).map(pub),
    top_artists: arts.map(a => ({ artist: a.artist, plays: a.plays, minutes: a.secs / 60, share: a.plays / mx })),
    on_repeat: lib.filter(l => l.p30 > 0).sort((a, b) => b.p30 - a.p30).slice(0, 10).map(l => ({ ...pub(l), plays_30d: l.p30 })) };
};
const pick = (arr, k, skip) => arr.filter(t => t.title !== skip).sort(() => Math.random() - .5).slice(0, k);
const lines = ['Die Sonne fällt hinter den Horizont', 'Chrom auf dem Armaturenbrett', 'Kassette dreht sich im Dauerlauf', 'Der Bass kommt aus dem Kofferraum', 'Wir fahren Richtung Neonlicht', 'Alles flimmert, alles glänzt', 'Noch einmal zurückgespult', 'Und der Refrain kommt wieder'];

window.fetch = async (url, opt = {}) => { const u = String(url); if (!u.startsWith('/api')) return real(url, opt);
  const J = (d, code = 200) => new Response(JSON.stringify(d), { status: code, headers: { 'Content-Type': 'application/json' } });
  const body = () => { try { return JSON.parse(opt.body || '{}'); } catch (e) { return {}; } };
  await sleep(100);
  if (u.startsWith('/api/discover')) return J({ releases: A.map(albumOf), charts });
  if (u.startsWith('/api/album/')) { const a = A.find(x => x.id == u.split('/').pop()); return J({ ...albumOf(a), year: '1986', tracks: a.t }); }
  if (u.startsWith('/api/search')) { const q = decodeURIComponent((u.split('q=')[1] || '').split('&')[0]).toLowerCase();
    return J({ results: tracks.filter(t => (t.title + ' ' + t.artist + ' ' + t.album).toLowerCase().includes(q)), albums: A.filter(a => (a.title + ' ' + a.artist).toLowerCase().includes(q)).map(albumOf) }); }
  if (u.startsWith('/api/library/scan')) { await sleep(900); return J({ status: 'ok', added: 0, updated: 0, missing: 0, errors: 0, total: lib.length, seconds: 0.9 }); }
  if (u.startsWith('/api/library')) return J({ tracks: lib.map(pub), scanning: false });
  if (u.startsWith('/api/stats')) return J(stats());
  if (u.startsWith('/api/lyrics')) return J({ found: true, plain: '', synced: lines.map((text, i) => ({ t: i * 3, text })) });
  if (u.startsWith('/api/similar')) { const seed = decodeURIComponent((u.match(/title=([^&]*)/) || [])[1] || ''); await sleep(300);
    return J({ source: ['demo'], tracks: pick(tracks, 8, seed).map((t, i) => ({ ...t, kind: i % 3 === 2 ? 'discovery' : 'match', source: 'demo' })) }); }
  if (u.startsWith('/api/ai-playlist')) { await sleep(1400); return J({ prompt: body().prompt, tracks: pick(tracks, 10), unresolved: [] }); }
  if (u.startsWith('/api/feedback')) { const b = body(), l = lib.find(x => x.id === b.track_id || (x.artist === b.artist && x.title === b.title));
    if (!l) return J({ ok: false });
    if (b.event === 'complete') { l.pc++; l.p30++; l.secs += b.seconds_listened || 0; }
    else if (b.event === 'skip') { l.skips++; l.secs += b.seconds_listened || 0; }
    else if (b.event === 'partial') l.secs += b.seconds_listened || 0;
    else if (b.event === 'like') l.liked = 1; else if (b.event === 'unlike') l.liked = 0;
    return J({ ok: true, ...pub(l) }); }
  if (u.startsWith('/api/tracks/prepare')) { const b = body(); await sleep(1500);
    let l = lib.find(x => x.title === b.title && x.artist === b.artist);
    if (!l) { const t = tracks.find(x => x.title === b.title && x.artist === b.artist) || { ...b, seed: 99, cover_url: b.cover_url, album: b.album, artist_id: b.artist_id, deezer_id: b.deezer_id };
      l = { ...t, id: 'l' + lib.length, pc: 0, p30: 0, skips: 0, liked: 0, created: Date.now() / 1000, secs: 0, stream_url: wav(t.seed || 99) }; lib.push(l); }
    return J({ status: 'ready', stream_url: l.stream_url, id: l.id, track_id: l.id }); }
  return J({});
};
})();
'''

NOTE = ('<p class="demo-note">Demo mit Beispieldaten und synthetischen Tönen, ohne Server. '
        'Tipp auf einen Song, dann auf die Leiste unten für den Vollbild-Player. '
        '<a href="/?reset=1">Zur Server-Einrichtung</a></p>')
EXTRA_CSS = '''
.demo-note{margin:0 0 14px;padding:8px 12px;border:1px dashed #3a1a6e;border-radius:10px;color:var(--dim);font-size:12px;line-height:1.5}
.demo-note a{color:var(--cyan);font-weight:700;white-space:nowrap}
'''


def main():
    css = (S / "style.css").read_text("utf-8")
    html = (S / "index.html").read_text("utf-8")
    js = (S / "app.js").read_text("utf-8")
    body = html[html.index('<svg width="0"'):html.index('<script src="/app.js">')]
    assert body.count("</header>") == 1
    body = body.replace("</header>", "</header>\n  " + NOTE, 1)
    js = js.replace("if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});", "")
    out = ('<!doctype html>\n<html lang="de">\n<head>\n<meta charset="utf-8">\n'
           '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
           '<meta name="theme-color" content="#0b0221">\n<title>Ghettoblaster Demo</title>\n<style>\n'
           + css + EXTRA_CSS + '</style>\n</head>\n<body>\n' + body + '\n<script>' + MOCK + '</script>\n<script>' + js
           + '</script>\n</body>\n</html>\n')
    dest = ROOT / "www" / "demo.html"
    dest.write_text(out, "utf-8")
    print(f"{dest} ({len(out) // 1024} KB)")


if __name__ == "__main__":
    main()
