"""Selbstgehostete Musik-Web-App: lokale MP3-Bibliothek + Deezer-Metadaten + LRCLIB-Lyrics."""
import hashlib
import json
import os
import re
import shlex
import subprocess
import threading
from pathlib import Path
from typing import Optional

import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mutagen.id3 import APIC, ID3, ID3NoHeaderError, TALB, TIT2, TPE1
from mutagen.mp3 import MP3
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent
SONGS = BASE / "songs"
COVERS = BASE / "covers"
STATIC = BASE / "static"
LIBRARY_FILE = BASE / "library.json"
DEEZER = "https://api.deezer.com"
UA = {"User-Agent": "selfhosted-music-pwa/1.0"}

SONGS.mkdir(exist_ok=True)
COVERS.mkdir(exist_ok=True)

app = FastAPI(title="Music PWA")
lock = threading.RLock()


# ---------------------------------------------------------------- Bibliothek
def load_library() -> dict:
    with lock:
        if LIBRARY_FILE.exists():
            try:
                return json.loads(LIBRARY_FILE.read_text("utf-8"))
            except json.JSONDecodeError:
                pass
        return {}


def save_library(lib: dict) -> None:
    with lock:
        tmp = LIBRARY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(lib, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(LIBRARY_FILE)


def track_id(filename: str) -> str:
    return hashlib.sha1(filename.encode("utf-8")).hexdigest()[:12]


def safe_name(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", s).strip().strip(".") or "unknown"


def read_entry(path: Path, old: Optional[dict] = None) -> dict:
    """Liest ID3-Tags + Cover einer MP3 und baut den Library-Eintrag."""
    title, artist, album, duration = path.stem, "Unbekannt", "", 0.0
    if " - " in path.stem:
        artist, title = [x.strip() for x in path.stem.split(" - ", 1)]
    tid = track_id(path.name)
    cover = None
    try:
        audio = MP3(path)
        duration = audio.info.length
        tags = audio.tags
        if tags:
            title = str(tags["TIT2"]) if "TIT2" in tags else title
            artist = str(tags["TPE1"]) if "TPE1" in tags else artist
            album = str(tags["TALB"]) if "TALB" in tags else album
            for k in tags.keys():
                if k.startswith("APIC"):
                    ext = "png" if tags[k].mime.endswith("png") else "jpg"
                    cp = COVERS / f"{tid}.{ext}"
                    cp.write_bytes(tags[k].data)
                    cover = f"/covers/{cp.name}"
                    break
    except Exception:
        pass
    return {
        "id": tid,
        "title": title,
        "artist": artist,
        "album": album,
        "duration": round(duration, 1),
        "cover": cover,
        "filename": path.name,
        "play_count": (old or {}).get("play_count", 0),
    }


def sync_library() -> dict:
    """Gleicht library.json mit dem Inhalt von ./songs/ ab."""
    with lock:
        lib = load_library()
        files = {p.name: p for p in SONGS.glob("*.mp3")}
        for tid in [t for t, e in lib.items() if e["filename"] not in files]:
            del lib[tid]
        known = {e["filename"] for e in lib.values()}
        for name, p in files.items():
            if name not in known:
                e = read_entry(p)
                lib[e["id"]] = e
        save_library(lib)
        return lib


def public(e: dict) -> dict:
    return {**e, "stream_url": f"/stream/{e['filename']}"}


@app.on_event("startup")
def _startup():
    sync_library()


# ---------------------------------------------------------------- Deezer
def dz(path: str, **params) -> dict:
    try:
        r = requests.get(f"{DEEZER}{path}", params=params, headers=UA, timeout=10)
        r.raise_for_status()
        data = r.json()
    except requests.RequestException as e:
        raise HTTPException(502, f"Deezer nicht erreichbar: {e}")
    if isinstance(data, dict) and "error" in data:
        raise HTTPException(404, str(data["error"]))
    return data


def cover_of(o: dict) -> str:
    return o.get("cover_xl") or o.get("cover_big") or o.get("cover_medium") or o.get("cover") or ""


def cover_small_of(o: dict) -> str:
    """Kleineres Bild für Karten/Listen (spart Datenvolumen)."""
    return o.get("cover_medium") or o.get("cover_big") or o.get("cover") or o.get("cover_xl") or ""


def norm_track(t: dict, album: Optional[dict] = None) -> dict:
    alb = t.get("album") or album or {}
    return {
        "id": t.get("id"),
        "title": t.get("title"),
        "artist": (t.get("artist") or {}).get("name", ""),
        "album": alb.get("title", ""),
        "cover_url": cover_of(alb),
        "cover_small": cover_small_of(alb),
        "duration": t.get("duration", 0),
    }


def norm_album(a: dict) -> dict:
    return {
        "id": a.get("id"),
        "title": a.get("title"),
        "artist": (a.get("artist") or {}).get("name", ""),
        "cover_url": cover_of(a),
        "cover_small": cover_small_of(a),
    }


@app.get("/api/discover")
def discover():
    rel = dz("/editorial/0/releases", limit=20).get("data", [])
    charts = dz("/chart/0/tracks", limit=20).get("data", [])
    return {
        "releases": [norm_album(a) for a in rel],
        "charts": [norm_track(t) for t in charts],
    }


@app.get("/api/search")
def search(q: str = Query(..., min_length=1)):
    data = dz("/search", q=q, limit=30).get("data", [])
    return {"results": [norm_track(t) for t in data]}


@app.get("/api/album/{album_id}")
def album(album_id: int):
    a = dz(f"/album/{album_id}")
    info = norm_album(a)
    tracks = [norm_track(t, a) for t in a.get("tracks", {}).get("data", [])]
    for t in tracks:
        t["album"], t["cover_url"], t["cover_small"] = info["title"], info["cover_url"], info["cover_small"]
        t["artist"] = t["artist"] or info["artist"]
    return {**info, "year": (a.get("release_date") or "")[:4], "tracks": tracks}


@app.get("/api/library")
def library():
    lib = sync_library()
    items = sorted(lib.values(), key=lambda e: (e["artist"].lower(), e["title"].lower()))
    return {"tracks": [public(e) for e in items]}


# ---------------------------------------------------------------- Beschaffung
def acquire_local_audio(artist: str, title: str, target_path: str) -> bool:
    """PLATZHALTER: Besorgt die Audiodatei lokal.

    Ruft den Befehl aus der Umgebungsvariable AUDIO_FETCH_CMD auf. Platzhalter im
    Befehl: {artist}, {title}, {target}. Beispiel:
        AUDIO_FETCH_CMD='my-tool --artist {artist} --title {title} --out {target}'
    Ohne gesetzte Variable passiert nichts -> False.
    Die Quelle der Datei liegt in deiner Verantwortung (nur Material, das du
    besitzen/nutzen darfst).
    """
    cmd = os.environ.get("AUDIO_FETCH_CMD", "").strip()
    if not cmd:
        return False
    try:
        args = [
            a.format(artist=artist, title=title, target=target_path)
            for a in shlex.split(cmd)
        ]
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


class PrepareReq(BaseModel):
    title: str
    artist: str
    album: str = ""
    cover_url: str = ""


@app.post("/api/tracks/prepare")
def prepare(req: PrepareReq):
    name = f"{safe_name(req.artist)} - {safe_name(req.title)}.mp3"
    path = SONGS / name
    if not path.exists():
        with lock:  # verhindert doppelte Beschaffung desselben Tracks
            if not path.exists() and not acquire_local_audio(req.artist, req.title, str(path)):
                return {
                    "status": "unavailable",
                    "message": "Datei nicht lokal vorhanden und AUDIO_FETCH_CMD nicht gesetzt/fehlgeschlagen.",
                }
            embed_tags(path, req.title, req.artist, req.album, req.cover_url)
    sync_library()
    return {"status": "ready", "stream_url": f"/stream/{name}", "id": track_id(name)}


@app.post("/api/tracks/{tid}/played")
def played(tid: str):
    with lock:
        lib = load_library()
        if tid not in lib:
            raise HTTPException(404, "Track unbekannt")
        lib[tid]["play_count"] = lib[tid].get("play_count", 0) + 1
        save_library(lib)
        return {"play_count": lib[tid]["play_count"]}


# ---------------------------------------------------------------- Lyrics
LRC = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)")


@app.get("/api/lyrics")
def lyrics(artist: str, title: str, album: str = "", duration: int = 0):
    params = {"artist_name": artist, "track_name": title}
    if album:
        params["album_name"] = album
    if duration:
        params["duration"] = duration
    try:
        r = requests.get("https://lrclib.net/api/get", params=params, headers=UA, timeout=10)
    except requests.RequestException as e:
        raise HTTPException(502, f"LRCLIB nicht erreichbar: {e}")
    if r.status_code == 404:
        return {"found": False, "synced": [], "plain": ""}
    r.raise_for_status()
    d = r.json()
    synced = []
    for line in (d.get("syncedLyrics") or "").splitlines():
        m = LRC.match(line)
        if m:
            synced.append({"t": int(m[1]) * 60 + float(m[2]), "text": m[3].strip()})
    return {"found": bool(synced or d.get("plainLyrics")), "synced": synced,
            "plain": d.get("plainLyrics") or ""}


# ---------------------------------------------------------------- Streaming
@app.get("/stream/{filename}")
def stream(filename: str):
    p = (SONGS / filename).resolve()
    if p.parent != SONGS.resolve() or not p.is_file():
        raise HTTPException(404, "Datei nicht gefunden")
    return FileResponse(p, media_type="audio/mpeg")  # Starlette liefert Range-Support


app.mount("/covers", StaticFiles(directory=COVERS), name="covers")
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
