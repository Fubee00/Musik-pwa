# Ghettoblaster

Selbstgehostete Musik-Web-App (PWA) für die lokale MP3-Sammlung. Retro-Synthwave-Look, Mobile-First.

- **Backend:** Python 3, FastAPI (`main.py`), MP3s in `./songs/`, Metadaten in `./library.json`
- **Frontend:** Vanilla HTML/CSS/JS in `static/`
- **Android-App:** Capacitor-Hülle in `android/` + `www/` (Launcher mit Server-Adresse)

## Server starten

```bash
pip install -r requirements.txt
python3 main.py            # Port 8000, mit PORT=... änderbar
```

Der Server lauscht auf `0.0.0.0`. Daten liegen in `ghettoblaster.db` (SQLite, wird automatisch angelegt).

### Musiksammlung

- Lege Musik in `songs/`. **Unterordner und Symlinks werden rekursiv gefunden** (z. B. `songs/Artist/Album/Track.flac` oder ein Symlink auf eine externe Festplatte). Formate: `.mp3`, `.opus`, `.m4a`, `.flac`.
- Titel, Artist, Album, Dauer und eingebettete Cover kommen aus den Tags (Cover landen in `covers/`). Fehlen Tags, werden sie aus der Ordnerstruktur (`Artist/Album/Track`) bzw. dem Dateinamen abgeleitet.
- Der Scan läuft beim Start im Hintergrund und manuell über **Menü → Bibliothek synchronisieren** (`POST /api/library/scan`). Gelöschte oder nicht eingehängte Dateien werden nur als „fehlend“ markiert, Statistiken und Bewertungen bleiben erhalten.
- Anderer Speicherort: `SONGS_DIR=/mnt/hdd/musik python3 main.py`

### Umgebungsvariablen (alle optional)

| Variable | Zweck |
|---|---|
| `SONGS_DIR`, `DB_PATH`, `PORT` | Pfade und Port |
| `AUDIO_FETCH_CMD` | Befehl, der fehlende Tracks lokal besorgt: `tool --artist {artist} --title {title} --out {target}` |
| `AUDIO_FETCH_HOOK` | Alternativ Python-Hook `modul:funktion` mit `f(artist, title, target_path) -> bool` |
| `LASTFM_API_KEY` | Smart-Radio nutzt Last.fm `track.getSimilar` (echte Song-zu-Song-Ähnlichkeit). Ohne Key: Deezer Artist-Radio |
| `GEMINI_API_KEY` (`GEMINI_MODEL`) | KI-Mix über Google Gemini |
| `OPENAI_COMPATIBLE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL` | KI-Mix über Groq, Ollama o. Ä. (z. B. `http://localhost:11434/v1`) |

Die Quelle der Audiodateien (`AUDIO_FETCH_*`) liegt in deiner Verantwortung.

### Lern-Logik

Die App merkt sich, was du hörst (`play_history` in der DB). Bewertung pro Track (`affinity_score`): **fertig gehört** (über 70 %) +2, **Like** +5, **Skip** (unter 20 s) −2. Daraus entstehen Stats, „On Repeat“, das personalisierte Smart-Radio und der Kontext für KI-Mixe.

### API (Auswahl)

`GET /api/discover`, `/api/search`, `/api/album/{id}` (Deezer, 30 Min im RAM gecacht) · `GET /api/library`, `POST /api/library/scan` · `POST /api/tracks/prepare` · `GET /stream/{track_id}` (Range) · `POST /api/feedback` · `GET /api/similar` · `POST /api/ai-playlist` · `GET /api/stats` · `GET /api/lyrics`

## Android-APK (über GitHub Actions)

1. Repo auf GitHub → **Actions** → *Android APK* → **Run workflow** (läuft auch bei jedem Push auf `android/`, `www/`).
2. Nach ca. 5 bis 10 Minuten unter *Artifacts* **ghettoblaster-debug-apk** herunterladen, entpacken.
3. `app-debug.apk` aufs Handy kopieren und installieren (Installation aus unbekannten Quellen erlauben).

### Verbindung über Tailscale

1. Tailscale auf PC/Server **und** Handy installieren, beide im selben Tailnet.
2. Server auf dem PC starten (`python3 main.py`).
3. App öffnen, Adresse eintragen: Tailscale-IP (`100.x.y.z:8000`) oder MagicDNS-Name (`mein-pc.dein-tailnet.ts.net:8000`).
4. Die Adresse wird gespeichert. **Ändern:** in der App den Header (Logo) ca. 1 Sekunde gedrückt halten.

Hinweis: Die App spricht unverschlüsseltes HTTP (innerhalb von Tailscale ist der Verkehr trotzdem verschlüsselt). Wer HTTPS will: `tailscale serve --bg 8000` und dann die `https://…ts.net`-Adresse eintragen.

### Demo-Modus

Im Einrichtungsbildschirm der App startet **Überspringen** eine Demo mit Beispieldaten ohne Server (`www/demo.html`). Sie wird aus der echten Oberfläche generiert: nach Änderungen in `static/` einmal `python3 tools/build_demo.py` ausführen und `www/demo.html` mit committen.

### Lokal bauen (optional)

```bash
npm install
npx cap sync android
cd android && ./gradlew assembleDebug     # braucht JDK 21 + Android SDK
```

Die APK ist mit dem Debug-Key signiert. Für Releases später einen eigenen Keystore einrichten.
