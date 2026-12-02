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

Der Server lauscht auf `0.0.0.0`. MP3s einfach in `songs/` legen, beim Start werden sie samt ID3-Tags eingelesen.

`AUDIO_FETCH_CMD` (optional): externer Befehl, der fehlende Tracks lokal besorgt. Platzhalter `{artist}`, `{title}`, `{target}`.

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

### Lokal bauen (optional)

```bash
npm install
npx cap sync android
cd android && ./gradlew assembleDebug     # braucht JDK 21 + Android SDK
```

Die APK ist mit dem Debug-Key signiert. Für Releases später einen eigenen Keystore einrichten.
