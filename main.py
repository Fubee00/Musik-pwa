"""Ghettoblaster: selbstgehostete Musik-App.

- Lokale Bibliothek (rekursiver Scan, SQLite) + Deezer-Metadaten + LRCLIB-Lyrics
- Lern-Historie (Feedback), Smart-Radio, KI-Playlists, Statistiken
"""
import base64
import hashlib
import importlib
import json
import math
import os
import re
import shlex
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

import mutagen
import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mutagen.flac import Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TIT2, TPE1
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
SONGS_DIR = Path(os.environ.get("SONGS_DIR", BASE / "songs"))
COVERS = BASE / "covers"
STATIC = BASE / "static"
DB_PATH = Path(os.environ.get("DB_PATH", BASE / "ghettoblaster.db"))
LEGACY_JSON = BASE / "library.json"
DEEZER = "https://api.deezer.com"
UA = {"User-Agent": "selfhosted-ghettoblaster/1.0"}
AUDIO_EXT = {".mp3", ".opus", ".m4a", ".flac"}
MIME = {".mp3": "audio/mpeg", ".opus": "audio/ogg", ".m4a": "audio/mp4", ".flac": "audio/flac"}
CACHE_TTL = 30 * 60

SONGS_DIR.mkdir(parents=True, exist_ok=True)
COVERS.mkdir(exist_ok=True)

app = FastAPI(title="Ghettoblaster")


# ====================================================================== DB
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_db.execute("PRAGMA journal_mode=WAL")
_db.execute("PRAGMA synchronous=NORMAL")
dblock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks(
  id TEXT PRIMARY KEY,
  deezer_id INTEGER,
  title TEXT NOT NULL,
  artist TEXT NOT NULL,
  artist_id INTEGER,
  album TEXT DEFAULT '',
  duration REAL DEFAULT 0,
  cover_path TEXT,
  cover_url TEXT,
  file_path TEXT UNIQUE,
  size INTEGER DEFAULT 0,
  mtime REAL DEFAULT 0,
  missing INTEGER DEFAULT 0,
  liked INTEGER DEFAULT 0,
  play_count INTEGER DEFAULT 0,
  skip_count INTEGER DEFAULT 0,
  affinity_score REAL DEFAULT 0,
  total_seconds_listened REAL DEFAULT 0,
  created_at REAL,
  last_played_at REAL
);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS play_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  track_id TEXT NOT NULL,
  played_at REAL NOT NULL,
  seconds REAL DEFAULT 0,
  event TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hist_time ON play_history(played_at);
CREATE INDEX IF NOT EXISTS idx_hist_track ON play_history(track_id);
"""
with dblock:
    _db.executescript(SCHEMA)
    _db.commit()


def q(sql: str, params=()) -> list:
    with dblock:
        return _db.execute(sql, params).fetchall()


def x(sql: str, params=(), commit: bool = True):
    with dblock:
        cur = _db.execute(sql, params)
        if commit:
            _db.commit()
        return cur


# ====================================================================== Hilfen
def track_id(rel_posix: str) -> str:
    return hashlib.sha1(rel_posix.encode("utf-8")).hexdigest()[:12]


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s).strip().strip(".") or "unknown"


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def key_of(artist: str, title: str) -> str:
    return f"{norm(artist)}|{norm(title)}"


def public(r) -> dict:
    cover = f"/covers/{r['cover_path']}" if r["cover_path"] else (r["cover_url"] or "")
    return {
        "id": r["id"],
        "track_id": r["id"],
        "deezer_id": r["deezer_id"],
        "title": r["title"],
        "artist": r["artist"],
        "artist_id": r["artist_id"],
        "album": r["album"],
        "duration": round(r["duration"] or 0, 1),
        "cover": cover,
        "cover_url": cover,
        "cover_small": cover,
        "file_path": r["file_path"],
        "filename": Path(r["file_path"]).name,
        "play_count": r["play_count"],
        "skip_count": r["skip_count"],
        "affinity_score": r["affinity_score"],
        "total_seconds_listened": round(r["total_seconds_listened"] or 0, 1),
        "created_at": r["created_at"],
        "last_played_at": r["last_played_at"],
        "liked": bool(r["liked"]),
        "stream_url": f"/stream/{r['id']}",
    }


# ====================================================================== Metadaten lesen
def _first(v) -> str:
    if isinstance(v, (list, tuple)):
        return str(v[0]) if v else ""
    return str(v) if v else ""


def _cover_of(path: Path):
    """Eingebettetes Cover als (bytes, mime) oder (None, None)."""
    ext = path.suffix.lower()
    try:
        if ext == ".mp3":
            tags = ID3(path)
            for k in tags.keys():
                if k.startswith("APIC"):
                    return tags[k].data, tags[k].mime
        elif ext == ".flac":
            from mutagen.flac import FLAC
            pics = FLAC(path).pictures
            if pics:
                return pics[0].data, pics[0].mime
        elif ext == ".m4a":
            from mutagen.mp4 import MP4, MP4Cover
            covr = (MP4(path).tags or {}).get("covr")
            if covr:
                c = covr[0]
                return bytes(c), ("image/png" if c.imageformat == MP4Cover.FORMAT_PNG else "image/jpeg")
        elif ext == ".opus":
            from mutagen.oggopus import OggOpus
            for b64 in OggOpus(path).get("metadata_block_picture", []):
                p = Picture(base64.b64decode(b64))
                return p.data, p.mime
    except Exception:
        pass
    return None, None


def read_meta(path: Path) -> dict:
    out = {"title": "", "artist": "", "album": "", "duration": 0.0, "cover": None, "mime": None}
    try:
        f = mutagen.File(path, easy=True)
        if f is not None:
            out["duration"] = float(getattr(f.info, "length", 0) or 0)
            tags = f.tags or {}
            out["title"] = _first(tags.get("title")).strip()
            out["artist"] = _first(tags.get("artist") or tags.get("albumartist")).strip()
            out["album"] = _first(tags.get("album")).strip()
    except Exception:
        pass
    out["cover"], out["mime"] = _cover_of(path)
    return out


def derive_names(rel: Path, meta: dict):
    """Fehlende Tags aus Dateiname/Ordnerstruktur (Artist/Album/Track.ext) ergänzen."""
    title, artist, album = meta["title"], meta["artist"], meta["album"]
    stem = re.sub(r"^\d{1,3}[\s._-]+", "", rel.stem)
    if not title:
        if " - " in stem and not artist:
            artist, title = [p.strip() for p in stem.split(" - ", 1)]
        else:
            title = stem
    parts = rel.parts
    if not artist:
        artist = parts[-3] if len(parts) >= 3 else (parts[-2] if len(parts) == 2 else "Unbekannt")
    if not album and len(parts) >= 3:
        album = parts[-2]
    return title, artist, album


def save_cover(data: Optional[bytes], mime: Optional[str]) -> Optional[str]:
    if not data:
        return None
    ext = "png" if mime and "png" in mime else "jpg"
    name = f"{hashlib.sha1(data).hexdigest()[:16]}.{ext}"
    p = COVERS / name
    if not p.exists():
        p.write_bytes(data)
    return name


def index_file(full: Path, extra: Optional[dict] = None, commit: bool = True) -> str:
    """Liest eine Audiodatei ein und schreibt/aktualisiert sie in der DB. Gibt die Track-ID zurück."""
    rel = full.relative_to(SONGS_DIR)
    tid = track_id(rel.as_posix())
    st = full.stat()
    meta = read_meta(full)
    title, artist, album = derive_names(rel, meta)
    cover = save_cover(meta["cover"], meta["mime"])
    extra = extra or {}
    now = time.time()
    with dblock:
        if _db.execute("SELECT 1 FROM tracks WHERE id=?", (tid,)).fetchone():
            _db.execute(
                """UPDATE tracks SET title=?, artist=?, album=?, duration=?, cover_path=COALESCE(?, cover_path),
                   file_path=?, size=?, mtime=?, missing=0, deezer_id=COALESCE(?, deezer_id),
                   artist_id=COALESCE(?, artist_id), cover_url=COALESCE(?, cover_url) WHERE id=?""",
                (title, artist, album, meta["duration"], cover, rel.as_posix(), st.st_size, st.st_mtime,
                 extra.get("deezer_id"), extra.get("artist_id"), extra.get("cover_url") or None, tid))
        else:
            _db.execute(
                """INSERT INTO tracks(id, deezer_id, title, artist, artist_id, album, duration, cover_path, cover_url,
                   file_path, size, mtime, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (tid, extra.get("deezer_id"), title, artist, extra.get("artist_id"), album, meta["duration"], cover,
                 extra.get("cover_url") or None, rel.as_posix(), st.st_size, st.st_mtime, now))
        if commit:
            _db.commit()
    return tid


# ====================================================================== Bibliotheks-Scan
scan_lock = threading.Lock()
scan_state = {"running": False, "last": None}


def scan_library() -> dict:
    if not scan_lock.acquire(blocking=False):
        return {"status": "busy", "message": "Scan läuft bereits."}
    scan_state["running"] = True
    try:
        if not SONGS_DIR.is_dir():
            return {"status": "error", "message": f"{SONGS_DIR} nicht erreichbar (Festplatte eingehängt?)."}
        t0 = time.time()
        added = updated = errors = 0
        seen, visited, n = set(), set(), 0
        for dirpath, dirs, files in os.walk(SONGS_DIR, followlinks=True):
            real = os.path.realpath(dirpath)
            if real in visited:                 # Symlink-Schleifen vermeiden
                dirs[:] = []
                continue
            visited.add(real)
            dirs.sort()
            for fn in sorted(files):
                if Path(fn).suffix.lower() not in AUDIO_EXT or fn.startswith("."):
                    continue
                full = Path(dirpath) / fn
                try:
                    st = full.stat()
                    tid = track_id(full.relative_to(SONGS_DIR).as_posix())
                    seen.add(tid)
                    row = q("SELECT mtime, size, missing FROM tracks WHERE id=?", (tid,))
                    if row and abs(row[0]["mtime"] - st.st_mtime) < 1 and row[0]["size"] == st.st_size:
                        if row[0]["missing"]:
                            x("UPDATE tracks SET missing=0 WHERE id=?", (tid,), commit=False)
                        continue
                    index_file(full, commit=False)
                    updated += 1 if row else 0
                    added += 0 if row else 1
                    n += 1
                    if n % 100 == 0:
                        with dblock:
                            _db.commit()
                except Exception:
                    errors += 1
        gone = [r["id"] for r in q("SELECT id FROM tracks WHERE missing=0") if r["id"] not in seen]
        with dblock:
            _db.executemany("UPDATE tracks SET missing=1 WHERE id=?", [(i,) for i in gone])
            _db.commit()
        _apply_legacy_counts()
        total = q("SELECT COUNT(*) c FROM tracks WHERE missing=0")[0]["c"]
        res = {"status": "ok", "added": added, "updated": updated, "missing": len(gone), "errors": errors,
               "total": total, "seconds": round(time.time() - t0, 1)}
        scan_state["last"] = res
        return res
    finally:
        scan_state["running"] = False
        scan_lock.release()


def _apply_legacy_counts():
    """Einmalige Übernahme der Play-Counts aus der alten library.json."""
    if not LEGACY_JSON.exists():
        return
    try:
        old = json.loads(LEGACY_JSON.read_text("utf-8"))
        for e in old.values():
            if e.get("play_count"):
                x("UPDATE tracks SET play_count=MAX(play_count, ?) WHERE file_path=?",
                  (e["play_count"], e.get("filename")), commit=False)
        with dblock:
            _db.commit()
        LEGACY_JSON.rename(LEGACY_JSON.with_suffix(".json.migrated"))
    except Exception:
        pass


@app.on_event("startup")
def _startup():
    threading.Thread(target=scan_library, daemon=True).start()


@app.get("/api/library")
def library():
    rows = q("SELECT * FROM tracks WHERE missing=0 ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE")
    return {"tracks": [public(r) for r in rows], "scanning": scan_state["running"]}


@app.post("/api/library/scan")
def library_scan():
    return scan_library()


@app.get("/api/library/scan/status")
def library_scan_status():
    return scan_state


# ====================================================================== Deezer (mit 30-Min-RAM-Cache)
_cache: dict = {}
_cache_lock = threading.Lock()


def cached(key, fn: Callable):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return hit[1]
    val = fn()
    with _cache_lock:
        if len(_cache) > 800:
            for k in [k for k, v in _cache.items() if now - v[0] >= CACHE_TTL] or list(_cache)[:200]:
                _cache.pop(k, None)
        _cache[key] = (now, val)
    return val


def dz(path: str, **params) -> dict:
    def fetch():
        try:
            r = requests.get(f"{DEEZER}{path}", params=params, headers=UA, timeout=10)
            r.raise_for_status()
            data = r.json()
        except requests.RequestException as e:
            raise HTTPException(502, f"Deezer nicht erreichbar: {e}")
        if isinstance(data, dict) and "error" in data:
            raise HTTPException(404, str(data["error"]))
        return data
    return cached(("dz", path, tuple(sorted(params.items()))), fetch)


def cover_of(o: dict) -> str:
    return o.get("cover_xl") or o.get("cover_big") or o.get("cover_medium") or o.get("cover") or ""


def cover_small_of(o: dict) -> str:
    return o.get("cover_medium") or o.get("cover_big") or o.get("cover") or o.get("cover_xl") or ""


def norm_track(t: dict, album: Optional[dict] = None) -> dict:
    alb = t.get("album") or album or {}
    art = t.get("artist") or {}
    return {
        "id": t.get("id"),
        "deezer_id": t.get("id"),
        "title": t.get("title"),
        "artist": art.get("name", ""),
        "artist_id": art.get("id"),
        "album": alb.get("title", ""),
        "album_id": alb.get("id"),
        "cover_url": cover_of(alb),
        "cover_small": cover_small_of(alb),
        "duration": t.get("duration", 0),
    }


def norm_album(a: dict) -> dict:
    art = a.get("artist") or {}
    return {
        "id": a.get("id"),
        "title": a.get("title"),
        "artist": art.get("name", ""),
        "artist_id": art.get("id"),
        "cover_url": cover_of(a),
        "cover_small": cover_small_of(a),
    }


@app.get("/api/discover")
def discover():
    rel = dz("/editorial/0/releases", limit=20).get("data", [])
    charts = dz("/chart/0/tracks", limit=20).get("data", [])
    return {"releases": [norm_album(a) for a in rel], "charts": [norm_track(t) for t in charts]}


@app.get("/api/search")
def search(q: str = Query(..., min_length=1)):
    tracks = dz("/search", q=q, limit=30).get("data", [])
    try:
        albums = dz("/search/album", q=q, limit=12).get("data", [])
    except HTTPException:
        albums = []
    return {"results": [norm_track(t) for t in tracks], "albums": [norm_album(a) for a in albums]}


@app.get("/api/album/{album_id}")
def album(album_id: int):
    a = dz(f"/album/{album_id}")
    info = norm_album(a)
    tracks = []
    for t in a.get("tracks", {}).get("data", []):
        n = norm_track(t, a)
        n["album"], n["album_id"] = info["title"], info["id"]
        n["cover_url"], n["cover_small"] = info["cover_url"], info["cover_small"]
        n["artist"] = n["artist"] or info["artist"]
        n["artist_id"] = n["artist_id"] or info["artist_id"]
        tracks.append(n)
    return {**info, "year": (a.get("release_date") or "")[:4], "tracks": tracks}


# ====================================================================== Audio beschaffen / Prepare
def acquire_local_audio(artist: str, title: str, target_path: str) -> bool:
    """Besorgt die Audiodatei lokal. Zwei konfigurierbare Wege:

    1. AUDIO_FETCH_HOOK="modul:funktion": Python-Funktion f(artist, title, target_path) -> bool
    2. AUDIO_FETCH_CMD="tool --artist {artist} --title {title} --out {target}": externer Befehl ohne Shell

    Ohne Konfiguration passiert nichts (False). Die Quelle liegt in deiner Verantwortung.
    """
    Path(target_path).parent.mkdir(parents=True, exist_ok=True)
    hook = os.environ.get("AUDIO_FETCH_HOOK", "").strip()
    if hook and ":" in hook:
        try:
            mod, fn = hook.split(":", 1)
            ok = getattr(importlib.import_module(mod), fn)(artist, title, target_path)
            return bool(ok) and Path(target_path).exists()
        except Exception:
            return False
    cmd = os.environ.get("AUDIO_FETCH_CMD", "").strip()
    if not cmd:
        return False
    try:
        args = [a.format(artist=artist, title=title, target=target_path) for a in shlex.split(cmd)]
        subprocess.run(args, check=True, timeout=600, capture_output=True)
    except (subprocess.SubprocessError, OSError, KeyError, IndexError):
        return False
    return Path(target_path).exists()


def embed_tags(path: Path, title: str, artist: str, album: str, cover_url: str) -> None:
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    if album:
        tags.add(TALB(encoding=3, text=album))
    if cover_url:
        try:
            r = requests.get(cover_url, headers=UA, timeout=15)
            r.raise_for_status()
            mime = r.headers.get("content-type", "image/jpeg").split(";")[0]
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=r.content))
        except requests.RequestException:
            pass
    tags.save(path, v2_version=3)


def find_local(artist: str, title: str):
    rows = q("SELECT * FROM tracks WHERE missing=0 AND lower(trim(artist))=? AND lower(trim(title))=? LIMIT 1",
             (norm(artist), norm(title)))
    return rows[0] if rows else None


class PrepareReq(BaseModel):
    title: str
    artist: str
    album: str = ""
    cover_url: str = ""
    deezer_id: Optional[int] = None
    artist_id: Optional[int] = None


prepare_lock = threading.Lock()


@app.post("/api/tracks/prepare")
def prepare(req: PrepareReq):
    extra = {"deezer_id": req.deezer_id, "artist_id": req.artist_id, "cover_url": req.cover_url}
    local = find_local(req.artist, req.title)
    if local:
        x("""UPDATE tracks SET deezer_id=COALESCE(deezer_id, ?), artist_id=COALESCE(artist_id, ?),
             cover_url=COALESCE(cover_url, ?) WHERE id=?""",
          (req.deezer_id, req.artist_id, req.cover_url or None, local["id"]))
        return {"status": "ready", "stream_url": f"/stream/{local['id']}", "id": local["id"], "track_id": local["id"]}
    name = f"{safe_name(req.artist)} - {safe_name(req.title)}.mp3"
    path = SONGS_DIR / name
    with prepare_lock:   # verhindert doppelte Beschaffung desselben Tracks
        if not path.exists():
            if not acquire_local_audio(req.artist, req.title, str(path)):
                return {"status": "unavailable",
                        "message": "Datei nicht lokal vorhanden und keine Beschaffung konfiguriert (AUDIO_FETCH_CMD / AUDIO_FETCH_HOOK)."}
            embed_tags(path, req.title, req.artist, req.album, req.cover_url)
        tid = index_file(path, extra)
    return {"status": "ready", "stream_url": f"/stream/{tid}", "id": tid, "track_id": tid}


@app.get("/stream/{tid}")
def stream(tid: str):
    rows = q("SELECT file_path FROM tracks WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404, "Track unbekannt")
    p = SONGS_DIR / rows[0]["file_path"]          # Pfad stammt aus der DB (Scan), nicht vom Client
    if not p.is_file():
        raise HTTPException(404, "Datei nicht gefunden")
    return FileResponse(p, media_type=MIME.get(p.suffix.lower(), "application/octet-stream"))


# ====================================================================== Feedback / Lern-Logik
class FeedbackReq(BaseModel):
    track_id: Optional[str] = None
    artist: str = ""
    title: str = ""
    seconds_listened: float = 0
    event: str = Field(pattern="^(complete|skip|like|unlike|partial)$")


@app.post("/api/feedback")
def feedback(fb: FeedbackReq):
    row = None
    if fb.track_id:
        r = q("SELECT * FROM tracks WHERE id=?", (fb.track_id,))
        row = r[0] if r else None
    if row is None and fb.artist and fb.title:
        row = find_local(fb.artist, fb.title)
    if row is None:
        return {"ok": False, "message": "Track nicht in der lokalen Bibliothek."}
    tid, now, secs = row["id"], time.time(), max(0.0, float(fb.seconds_listened))
    if fb.event == "complete":
        x("""UPDATE tracks SET play_count=play_count+1, affinity_score=affinity_score+2,
             total_seconds_listened=total_seconds_listened+?, last_played_at=? WHERE id=?""", (secs, now, tid))
    elif fb.event == "skip":
        x("""UPDATE tracks SET skip_count=skip_count+1, affinity_score=affinity_score-2,
             total_seconds_listened=total_seconds_listened+? WHERE id=?""", (secs, tid))
    elif fb.event == "partial":
        x("UPDATE tracks SET total_seconds_listened=total_seconds_listened+?, last_played_at=? WHERE id=?",
          (secs, now, tid))
    elif fb.event == "like":
        x("UPDATE tracks SET affinity_score=affinity_score+5, liked=1 WHERE id=?", (tid,))
    elif fb.event == "unlike":
        x("UPDATE tracks SET affinity_score=affinity_score-5, liked=0 WHERE id=?", (tid,))
    x("INSERT INTO play_history(track_id, played_at, seconds, event) VALUES(?,?,?,?)", (tid, now, secs, fb.event))
    r = q("SELECT affinity_score, play_count, skip_count, liked FROM tracks WHERE id=?", (tid,))[0]
    return {"ok": True, "track_id": tid, "affinity_score": r["affinity_score"], "play_count": r["play_count"],
            "skip_count": r["skip_count"], "liked": bool(r["liked"])}


# ====================================================================== Smart-Radio
def lastfm_similar(artist: str, title: str, limit: int = 40) -> list:
    key = os.environ.get("LASTFM_API_KEY", "").strip()
    if not key:
        return []

    def fetch():
        try:
            r = requests.get("https://ws.audioscrobbler.com/2.0/", headers=UA, timeout=8, params={
                "method": "track.getSimilar", "artist": artist, "track": title, "autocorrect": 1,
                "limit": limit, "api_key": key, "format": "json"})
            r.raise_for_status()
            items = r.json().get("similartracks", {}).get("track", [])
        except (requests.RequestException, ValueError):
            return []
        return [{"artist": (i.get("artist") or {}).get("name", ""), "title": i.get("name", ""),
                 "match": float(i.get("match") or 0)} for i in items if i.get("name")]
    return cached(("lastfm", norm(artist), norm(title), limit), fetch)


def resolve_on_deezer(artist: str, title: str) -> Optional[dict]:
    a, t = artist.replace('"', ""), title.replace('"', "")
    for qs in (f'artist:"{a}" track:"{t}"', f"{a} {t}"):
        try:
            data = dz("/search", q=qs, limit=1).get("data", [])
        except HTTPException:
            return None
        if data:
            return norm_track(data[0])
    return None


def resolve_many(items: list, workers: int = 6) -> list:
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(lambda i: resolve_on_deezer(i["artist"], i["title"]), items))


def artist_id_for(artist: str) -> Optional[int]:
    try:
        d = dz("/search/artist", q=artist, limit=1).get("data", [])
        return d[0]["id"] if d else None
    except HTTPException:
        return None


@app.get("/api/similar")
def similar(artist: str, title: str, artist_id: Optional[int] = None, limit: int = Query(15, ge=1, le=50)):
    cands, source = [], []
    # Quelle 1: Last.fm (nur mit API-Key), echte Song-zu-Song-Ähnlichkeit künstlerübergreifend
    lf = lastfm_similar(artist, title)[:40]
    if lf:
        source.append("lastfm")
        for item, tr in zip(lf, resolve_many(lf)):
            if tr:
                cands.append({**tr, "sim": item["match"] or 0.5, "source": "lastfm"})
    # Quelle 2: Deezer Artist-Radio (kostenloser Fallback, ergänzt auch zu wenige Last.fm-Treffer)
    if len(cands) < limit * 2:
        aid = artist_id or artist_id_for(artist)
        if aid:
            try:
                radio = dz(f"/artist/{aid}/radio", limit=40).get("data", [])
                source.append("deezer-radio")
                for rank, t in enumerate(radio):
                    cands.append({**norm_track(t), "sim": max(0.2, 1.0 - rank * 0.025), "source": "deezer-radio"})
            except HTTPException:
                pass
    if not cands:
        return {"tracks": [], "source": source}

    # Personalisierung aus meiner Historie
    art_aff = {r["a"]: r for r in q("""SELECT lower(trim(artist)) a, SUM(affinity_score) s, SUM(play_count) p
                                        FROM tracks WHERE missing=0 GROUP BY a""")}
    trk_aff = {key_of(r["artist"], r["title"]): r["affinity_score"]
               for r in q("SELECT artist, title, affinity_score FROM tracks WHERE missing=0")}
    recent = {key_of(r["artist"], r["title"]) for r in q(
        """SELECT DISTINCT t.artist, t.title FROM play_history h JOIN tracks t ON t.id=h.track_id
           WHERE h.played_at>=?""", (time.time() - 72 * 3600,))}
    seed = key_of(artist, title)

    scored, seen = [], set()
    for c in cands:
        k = key_of(c["artist"], c["title"])
        if k in seen or k == seed or k in recent:
            continue
        seen.add(k)
        a = norm(c["artist"])
        aff = art_aff[a]["s"] if a in art_aff else 0.0
        taff = trk_aff.get(k)
        if (taff is not None and taff < 0) or aff <= -6:      # klar abgelehnt: raus
            continue
        score = c["sim"] + math.tanh(aff / 10) * 0.6 + (math.tanh(taff / 6) * 0.4 if taff is not None else 0)
        familiar = a in art_aff or aff > 0
        scored.append({**c, "score": round(score, 3), "familiar": familiar})
    scored.sort(key=lambda c: c["score"], reverse=True)

    # ca. 70 % am besten passende Songs (Künstler aus meiner Historie zuerst), ca. 30 % echte Entdeckungen
    # (Künstler, die ich noch nicht kenne); max. 2 Songs pro Künstler
    match_n = int(limit * 0.7 + 0.5)
    per_artist: dict = {}
    chosen: set = set()

    def take(pool, n, kind):
        out = []
        for c in pool:
            k, a = key_of(c["artist"], c["title"]), norm(c["artist"])
            if len(out) >= n:
                break
            if k in chosen or per_artist.get(a, 0) >= 2:
                continue
            per_artist[a] = per_artist.get(a, 0) + 1
            chosen.add(k)
            out.append({**c, "kind": kind})
        return out
    matched = take([c for c in scored if c["familiar"]], match_n, "match")
    matched += take(scored, match_n - len(matched), "match")                       # Rest: beste Treffer
    disc = take([c for c in scored if not c["familiar"]], limit - len(matched), "discovery")
    disc += take(scored, limit - len(matched) - len(disc), "match")                # Pool zu klein: auffüllen
    out = []
    while matched or disc:                                    # alle 3. Stelle eine Entdeckung
        use_disc = (len(out) + 1) % 3 == 0
        pool = disc if ((use_disc and disc) or not matched) else matched
        out.append(pool.pop(0))
    return {"tracks": out[:limit], "source": source}


# ====================================================================== KI-Playlist
class AIReq(BaseModel):
    prompt: str = Field(min_length=2, max_length=500)
    use_my_taste: bool = False
    count: int = Field(20, ge=5, le=40)


def extract_json(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r"\[.*\]", text, re.S)
        if not m:
            raise ValueError("Keine JSON-Liste in der KI-Antwort")
        data = json.loads(m.group(0))
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    return data


def llm_complete(prompt: str) -> str:
    gem = os.environ.get("GEMINI_API_KEY", "").strip()
    if gem:
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": gem, "Content-Type": "application/json"}, timeout=60,
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}})
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    base = os.environ.get("OPENAI_COMPATIBLE_URL", "").strip().rstrip("/")
    if base:
        headers = {"Content-Type": "application/json"}
        if os.environ.get("OPENAI_API_KEY"):
            headers["Authorization"] = f"Bearer {os.environ['OPENAI_API_KEY']}"
        r = requests.post(f"{base}/chat/completions", headers=headers, timeout=120, json={
            "model": os.environ.get("OPENAI_MODEL", "llama-3.3-70b-versatile"),
            "messages": [{"role": "user", "content": prompt}], "temperature": 0.9})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
    raise HTTPException(503, "Kein KI-Anbieter konfiguriert: GEMINI_API_KEY oder OPENAI_COMPATIBLE_URL (+ OPENAI_API_KEY, OPENAI_MODEL) setzen.")


@app.post("/api/ai-playlist")
def ai_playlist(req: AIReq):
    ctx = ""
    if req.use_my_taste:
        top = q("SELECT artist, title, affinity_score FROM tracks WHERE missing=0 AND affinity_score>0 "
                "ORDER BY affinity_score DESC LIMIT 15")
        skipped = q("SELECT artist, title, skip_count FROM tracks WHERE missing=0 AND skip_count>0 "
                    "ORDER BY skip_count DESC, affinity_score ASC LIMIT 10")
        if top:
            ctx += "Meine Lieblingssongs (höchste Bewertung zuerst):\n" + "\n".join(
                f"- {r['artist']} - {r['title']}" for r in top) + "\n"
        if skipped:
            ctx += "Songs, die ich oft überspringe (vermeiden, auch ähnliche):\n" + "\n".join(
                f"- {r['artist']} - {r['title']}" for r in skipped) + "\n"
    prompt = (
        f"Du bist ein Musik-Kurator. Erstelle eine Playlist mit genau {req.count} echten, existierenden Songs "
        f"zum Wunsch: \"{req.prompt}\".\n{ctx}"
        + ("Mische ca. 70 % Songs, die zu meinem Geschmack passen, mit ca. 30 % neuen Entdeckungen.\n" if ctx else "")
        + "Keine Duplikate. Antworte AUSSCHLIESSLICH mit einem JSON-Array in dieser Form, ohne Erklärung: "
          '[{"artist": "Künstlername", "title": "Songtitel"}]'
    )
    try:
        text = llm_complete(prompt)
    except HTTPException:
        raise
    except (requests.RequestException, KeyError, IndexError, ValueError) as e:
        raise HTTPException(502, f"KI-Anfrage fehlgeschlagen: {e}")
    try:
        items = [i for i in extract_json(text) if isinstance(i, dict) and i.get("artist") and i.get("title")]
    except ValueError as e:
        raise HTTPException(502, f"KI-Antwort nicht lesbar: {e}")
    items = items[:req.count + 5]
    resolved, unresolved, seen = [], [], set()
    for item, tr in zip(items, resolve_many(items, workers=8)):
        if not tr:
            unresolved.append({"artist": item["artist"], "title": item["title"]})
            continue
        k = key_of(tr["artist"], tr["title"])
        if k not in seen:
            seen.add(k)
            resolved.append(tr)
    return {"prompt": req.prompt, "tracks": resolved, "unresolved": unresolved}


# ====================================================================== Stats
@app.get("/api/stats")
def stats():
    since = time.time() - 30 * 86400
    total_sec = q("SELECT COALESCE(SUM(total_seconds_listened),0) s FROM tracks")[0]["s"]
    sec30 = q("SELECT COALESCE(SUM(seconds),0) s FROM play_history WHERE played_at>=? AND event IN ('complete','skip','partial')",
              (since,))[0]["s"]
    n, size = (lambda r: (r["n"], r["b"]))(q("SELECT COUNT(*) n, COALESCE(SUM(size),0) b FROM tracks WHERE missing=0")[0])
    top_tracks = [public(r) for r in q(
        "SELECT * FROM tracks WHERE missing=0 AND play_count>0 ORDER BY play_count DESC, total_seconds_listened DESC LIMIT 10")]
    arts = q("""SELECT MAX(artist) artist, SUM(play_count) plays, SUM(total_seconds_listened) secs
                FROM tracks WHERE missing=0 GROUP BY lower(trim(artist)) HAVING plays>0 OR secs>0
                ORDER BY plays DESC, secs DESC LIMIT 5""")
    mx = max([a["plays"] for a in arts] + [1])
    top_artists = [{"artist": a["artist"], "plays": a["plays"], "minutes": round(a["secs"] / 60, 1),
                    "share": round(a["plays"] / mx, 3)} for a in arts]
    rep = q("""SELECT t.*, COUNT(*) c FROM play_history h JOIN tracks t ON t.id=h.track_id
               WHERE h.event='complete' AND h.played_at>=? AND t.missing=0
               GROUP BY h.track_id ORDER BY c DESC, MAX(h.played_at) DESC LIMIT 10""", (since,))
    on_repeat = [{**public(r), "plays_30d": r["c"]} for r in rep]
    return {
        "total_minutes": round(total_sec / 60, 1),
        "minutes_30d": round(sec30 / 60, 1),
        "total_tracks_offline": n,
        "storage_bytes": size,
        "storage_mb": round(size / 1024 ** 2, 1),
        "storage_gb": round(size / 1024 ** 3, 2),
        "top_tracks": top_tracks,
        "top_artists": top_artists,
        "on_repeat": on_repeat,
    }


# ====================================================================== Lyrics
LRC = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")


def _lrclib(path: str, params: dict):
    r = requests.get(f"https://lrclib.net{path}", params=params, headers=UA, timeout=10)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


@app.get("/api/lyrics")
def lyrics(artist: str, title: str, album: str = "", duration: int = 0):
    params = {"artist_name": artist, "track_name": title}
    if album:
        params["album_name"] = album
    if duration:
        params["duration"] = duration
    try:
        d = _lrclib("/api/get", params)
        if d is None:   # Fallback: weniger strenge Suche
            hits = _lrclib("/api/search", {"artist_name": artist, "track_name": title}) or []
            d = next((h for h in hits if h.get("syncedLyrics")), hits[0] if hits else None)
    except requests.RequestException as e:
        raise HTTPException(502, f"LRCLIB nicht erreichbar: {e}")
    if not d:
        return {"found": False, "synced": [], "plain": "", "syncedLyrics": "", "plainLyrics": ""}
    synced = [{"t": int(m[1]) * 60 + float(m[2]), "text": m[3].strip()}
              for m in (LRC.match(line) for line in (d.get("syncedLyrics") or "").splitlines()) if m]
    return {"found": bool(synced or d.get("plainLyrics")), "synced": synced, "plain": d.get("plainLyrics") or "",
            "syncedLyrics": d.get("syncedLyrics") or "", "plainLyrics": d.get("plainLyrics") or ""}


# ====================================================================== Statische Dateien
app.mount("/covers", StaticFiles(directory=COVERS), name="covers")
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
