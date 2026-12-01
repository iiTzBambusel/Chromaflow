<p align="left">
  <img src="extension/icons/logo.svg" alt="Chromaflow Logo" width="64" height="64" />
</p>

# Chromaflow

Real-time audio analysis browser extension (BPM, musical key, Camelot code, track recognition & harmonic matching) for Chromium-based browsers, powered by a local Python FastAPI backend.

---

## Features im Überblick

- **Live-BPM & Tonarterkennung:** Echtzeit-Audio-Streaming (`1.5 s`-Intervalle) mit Overlap-Discard-Resampling auf `22.05 kHz`, HPSS + `chroma_cqt`, kalibrierter Konfidenz und zustandsbehaftetem `StreamSmoother` (Oktav-Lock & Hysterese).
- **Hybride Track-Erkennung:** Akustisches Fingerprinting (`shazamio`) mit iTunes-Fallback/Enrichment, 3-Versuche-Upgrade-State-Machine und SSRF-gehärtetem lokalem Cover-Proxy (`/api/cover/{cover_id}`).
- **Harmonic Matching Engine:** Kompatible Track-Empfehlungen nach Camelot Wheel (`1A`–`12B`), BPM-Korridor (`±3 %` sowie Half-/Double-Time), Genre-Kohärenz und Artist-Diversität über `data/tracks.db` (~77k Tracks) oder eingebauten Offline-Seed-Katalog.
- **Manifest-V3-Studio-UI:** Kompakter Popup-Player (`380 × max 580 px`) mit `24`-Segment-LED-VU-Meter (`0 %` Hintergrund-CPU via `chrome.runtime.connect`), lokal gebündelten OFL-WOFF2-Fonts und Allowlist-validierten Plattform-Links (Spotify, YouTube, SoundCloud).

---

## Dokumentation, Roadmap & Konzepte

- [Projekt- und Phasenplan](docs/PROJECT_PLAN.md)
- [Changelog](CHANGELOG.md)
- [Ideen-Backlog & Someday / Maybe](docs/BACKLOG.md)
- [Security Policy](SECURITY.md) & [Sicherheitsarchitektur & Hardening-Übersicht](docs/SECURITY.md)
- [Popup Styleguide & Layout-Spezifikation](docs/STYLEGUIDE.md)

### Wissensspeicher & Konzepte (Didaktische Dokumentation)

Zu jedem Entwicklungsschritt und architektonischen Konzept existieren begleitende Dokumentationen mit Diagrammen und theoretischen Hintergründen:

- [Konzept 01: Networking, ASGI & CORS](docs/concepts/01_networking_asgi_cors.md) – WSGI vs. ASGI (Uvicorn), Netzwerkbrücke (`0.0.0.0`) und Cross-Origin Resource Sharing.
- [Konzept 02: Digitale Audio-Grundlagen & PCM](docs/concepts/02_digital_audio_pcm_basics.md) – Sampling (Nyquist-Shannon), Bittiefe (Int16 vs. Float32), WAV/RIFF-Container und Mono-Downmixing.
- [Konzept 03: Fourier-Transformation, Chromagramme & Key Detection](docs/concepts/03_dsp_fourier_chroma_key.md) – STFT, 12-Klassen-Chromagramm, Temperley/Krumhansl-Schmuckler Key-Profile und zentrierte Kosinus-Ähnlichkeit.
- [Konzept 04: Tempo- & BPM-Erkennung (Onset-Envelope & Autokorrelation)](docs/concepts/04_dsp_tempo_onset_autocorrelation.md) – Transienten-Erkennung (SuperFlux), zentrierte Autokorrelation, Log-Normal-Tempo-Prior und parabolische Peak-Interpolation.
- [Konzept 05: Vereinheitlichte Analyse-Pipeline, Ringpuffer & Non-Blocking ASGI](docs/concepts/05_unified_pipeline_and_ring_buffer.md) – Analyse-Fassade (`ok`/`buffering`/`silent`), Sliding-Window-Ringpuffer, Session-Lifecycle (TTL/LRU) und `asyncio.to_thread`.
- [Konzept 06: Chromium Manifest V3 Architektur, Service Worker & Security by Design](docs/concepts/06_manifest_v3_architecture.md) – Ephemerer Service Worker, `chrome.runtime.onMessage`-Muster, `AbortController`, XSS-sicheres DOM-Rendering und Playwright-Chromium-E2E-Tests.
- [Konzept 07: Offscreen Documents, Tab-Audio-Capture & Web Audio Passthrough](docs/concepts/07_offscreen_tab_capture_passthrough.md) – `chrome.offscreen` (`Reason.USER_MEDIA`) mit Concurrency-Lock, synchrones `chrome.tabCapture.getMediaStreamId()`, Web-Audio-Passthrough (`AudioDestinationNode`) und Lifecycle-Reconciliation.
- [Konzept 08: AudioWorklet PCM-Abgriff, Sliding-Window-Ringpuffer & Streaming-Dispatcher](docs/concepts/08_audio_worklet_ring_buffer_dispatcher.md) – `AudioWorkletNode` mit `GainNode(0)`, dynamischer `5 s`-Ringpuffer, Anti-Aliasing-Resampling (`OfflineAudioContext` -> `22.05 kHz`), RIFF/WAVE-Encoding, UUID-Sessions und Backoff-Reconnect.
- [Konzept 09: Cyberpunk Studio UI, Zweikanal-State-Management, VU-Telemetrie & Camelot-Wheel](docs/concepts/09_popup_ui_state_and_vu_telemetry.md) – Storage vs. `chrome.runtime.connect`-Port (`0 %` Hintergrund-CPU), dBFS/24-Segment-VU-Meter, Camelot Wheel (`1A`–`12B`) + `±3 %` BPM, lokale OFL-WOFF2-Fonts und XSS-/Motion-Schutz.
- [Konzept 10: Live-Audio-Optimierung (Overlap-Discard-Resampling, HPSS, `chroma_cqt` & Session-Smoothing)](docs/concepts/10_live_audio_hpss_cqt_smoothing_and_resampling.md) – Nahtloses `gcd`-Overlap-Discard-Resampling (`96 -> 22.05 kHz`), harmonisch-perkussive Trennung (HPSS) + `chroma_cqt`, Confidence-Kalibrierung und zustandsbehafteter `StreamSmoother` mit Oktav-Lock & Hysterese.
- [Konzept 11: Akustisches Fingerprinting, Upgrade-State-Machine & SSRF-freier Cover-Proxy](docs/concepts/11_audio_fingerprinting_metadata_and_cover_proxy.md) – Constellation Maps (`shazamio`), 3-Versuche-Upgrade-State-Machine mit iTunes-Fallback/Enrichment, False-Positive-Schutz und SSRF-gehärteter `/api/cover/{cover_id}`-Proxy.
- [Konzept 12: Harmonic Matching Engine, Indizierte SQLite-Datenbank & Sichere Plattform-Links](docs/concepts/12_harmonic_matching_engine_and_platform_links.md) – 2-Stufen-Katalog (`data/tracks.db` mit ~77k Tracks + Seed-Fallback), Camelot-/BPM-/Genre-Scoring, Artist-Diversität, Efraimidis–Spirakis Shuffle & Defense-in-Depth `https://`-Plattform-Links.
- [Konzept 13: Security-Hardening, SemVer-Sync, `pip-audit` & CI/CD-Release-Pipeline](docs/concepts/13_security_hardening_ci_cd_and_release.md) – `create_app()`-Factory, Fail-Closed Extension-ID-Pinning, `CHROMAFLOW_ENABLE_DOCS`, `pip-audit`, SemVer/MV3-`version_name` & Least-Privilege GitHub Actions.

---

## Backend Setup (Linux / macOS / WSL2)

Voraussetzung: **Python >= 3.10**.

### 1. Abhängigkeiten installieren (empfohlen via `venv`)

```bash
python3 -m venv .venv
source .venv/bin/activate

# Nur Backend-Laufzeit:
pip install -r requirements.txt

# Entwicklung & vollständige Test-Suite (inkl. pytest + Playwright):
pip install -r requirements-dev.txt
python3 -m playwright install chromium
```

> **Hinweis für WSL2-Setups (Windows + Linux):** Auf Linux/WSL2 benötigt Playwright ggf. zusätzlich Systembibliotheken (`python3 -m playwright install-deps chromium`). In der WSL2-Referenzumgebung des Maintainers läuft Python ohne `venv` (`pip install ... --break-system-packages`); `scripts/doctor.py` prüft optional spezifisch auf WSL2.

### 2. Bereitschaftscheck (Doctor)

Mit dem Diagnose-Skript lässt sich das Setup (Umgebung, Python >= 3.10, installierte Pakete, Port 8000, Git-Synchronisation und Tests) validieren:

```bash
python3 scripts/doctor.py
# Nur Python- & Paketversionen schnell prüfen (ohne Git/Tests):
python3 scripts/doctor.py --versions
```

### 3. Große lokale Track-Datenbank importieren (optional, empfohlen für Matching Tracks)

Ohne Import nutzt `POST /api/matches` automatisch den eingebauten Offline-Seed-Katalog (`75` Tracks über alle `24` Camelot-Keys). Für maximale Song-Auswahl lässt sich einmalig (ohne Account/API-Key, ~14–15 MiB auf Disk) das öffentliche Spotify-Tracks-Dataset in eine indizierte lokale SQLite-Datenbank importieren:

```bash
python3 scripts/import_tracks_db.py
# Oder eine eigene CSV-Datei importieren:
python3 scripts/import_tracks_db.py --csv /pfad/zu/tracks.csv
```

Die erzeugte Datei `data/tracks.db` steht in `.gitignore` und wird vom Backend automatisch im Read-Only-Modus erkannt.

### 4. Backend starten

```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
# oder direkt (ohne Auto-Reload z. B. mit CHROMAFLOW_RELOAD=false):
python3 backend/main.py
```

Das Backend ist anschließend unter `http://localhost:8000` sowohl lokal als auch aus einem Windows-Browser (bei WSL2-Backend) erreichbar.

> **Sicherheitshinweise & Hardening-Optionen:** Das Backend akzeptiert standardmäßig nur Anfragen von `localhost:8000` und `chrome-extension://`-Origins (ohne Credentials), blockiert fremde schreibende Cross-Origin-Requests (`HTTP 403`) und begrenzt Uploads auf **10 MiB** (`HTTP 413`) sowie Audio-Clips auf **30 s**. Optional lässt sich der Zugriff per `CHROMAFLOW_ALLOWED_EXTENSION_IDS=<id>` auf deine eigene Extension-ID pinnen, und `CHROMAFLOW_RELOAD=false` (bzw. `CHROMAFLOW_ENABLE_DOCS=false`) deaktiviert `/docs` & `/openapi.json`. Details (inkl. WSL2-Firewall-Check) in [SECURITY.md](SECURITY.md) und [docs/SECURITY.md](docs/SECURITY.md).

### 5. Tests & Security-Checks ausführen

```bash
# Vollständige Suite (Backend + Extension Manifest + Chromium E2E via Playwright):
pytest -v

# Gezielt nur Backend- oder nur Extension-Tests:
pytest -v tests/backend
pytest -v tests/extension

# SemVer-Synchronisation & Dependency-CVE-Audit:
python3 scripts/check_version_sync.py
pip-audit -r requirements-dev.txt
```

### 6. Endpunkte

| Methode | Pfad | Beschreibung | Beispiel-Antwort |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Server-Status und Healthcheck | `{"status": "ok", "service": "chromaflow-backend"}` |
| `POST` | `/api/analyze` | Tonart- & Tempoanalyse von WAV-Chunks (Multipart oder Raw-Bytes; optional `?session_id=<id>&reset=false` für 10s-Ringpuffer) | `{"status": "ok", "bpm": 128.21, "key": "A Minor", "confidence": 0.7412, "duration": 5.0, "key_confidence": 0.7287, "bpm_confidence": 0.7537, "sample_rate": 44100, "session_id": null, "regime_epoch": 0}` |
| `POST` | `/api/identify` | Hybride Track-Erkennung (`shazamio` + iTunes-Fallback/Enrichment) auf dem aktiven Session-Ringpuffer | `{"status": "matched", "source": "fingerprint", "title": "Midnight City", "artist": "M83", "genre": "Synthpop", "cover_url": "/api/cover/...", "is_provisional": false, "can_upgrade": false, "scan_attempts": 1, "max_scan_attempts": 3, "session_id": "..."}` |
| `POST` | `/api/matches` | Harmonische Track-Empfehlungen nach Camelot-Kompatibilität, BPM-Korridor (`±3 %`/Half-/Double-Time), Genre, Artist-Diversität & Shuffle-Variation inkl. Allowlist-geprüfter Plattform-Links | `{"status": "ok", "query_bpm": 128.0, "query_key": "A Minor", "query_camelot": "8A", "compatible_camelots": ["7A", "8A", "9A", "8B"], "catalog_source": "sqlite", "catalog_size": 77148, "total_candidates": 927, "matches": [...]}` |
| `GET` | `/api/cover/{cover_id}` | SSRF-freier, lokal gecachter Album-Cover-Proxy (nur validierte HTTPS-Allowlist-Hosts & Magic-Byte-geprüftes JPEG/PNG/WebP) | Binäre Bilddaten (`image/jpeg`, `image/png`, `image/webp`) |
| `DELETE` | `/api/sessions/{session_id}` | Löscht Ringpuffer und Track-Erkennungszustand einer aktiven Streaming-Session | `{"status": "cleared", "session_id": "tab-1"}` |

---

## Browser-Extension (Chrome / Brave / Edge)

Die Manifest-V3-Erweiterung liegt ohne Build-Schritt unter [`extension/`](extension/manifest.json) und kann direkt in jedem modernen Chromium-Browser (≥ 121) geladen werden:

1. Öffne die Erweiterungsseite deines Browsers (`chrome://extensions`, `brave://extensions` oder `edge://extensions`).
2. Aktiviere oben rechts den **Entwicklermodus**.
3. Klicke auf **Entpackte Erweiterung laden** und wähle den Ordner `extension/` aus diesem Repository aus.
   *(Hinweis für Windows-Browser mit WSL2-Backend: Den Ordner über den WSL-UNC-Pfad auswählen und `<user>`/`<pfad-zu>` entsprechend anpassen. **Performance-Tipp:** Da Brave bei `\\wsl.localhost\...` über die 9P-Bridge beim ersten Öffnen spürbar langsamer lädt, kopiere `extension/` für den schnellen Alltag (`< 50 ms` Popup-Start) bei Bedarf einfach in einen normalen Windows-Ordner, z. B. `C:\Tools\Chromaflow\extension`:)*
   ```text
   \\wsl.localhost\Ubuntu\home\<user>\<pfad-zu>\Chromaflow\extension
   ```
4. Öffne das Chromaflow-Popup in der Toolbar auf einem Tab mit Audio (z. B. YouTube oder SoundCloud):
   - **Toolbar-Badge:** `LIVE` (neon-magenta = aktives Tab-Audio-Capture), sonst Health-Status: `OK` (grün = Backend erreichbar), `OFF` (rot = Backend offline/Timeout), `ERR` (orange = falscher Server/Vertragsfehler).
   - **Header & Einklappbarer Diagnose-Drawer (`380 × max 580 px`):** Kompakte Studio-Oberfläche im **Cyberpunk / Dark Studio Telemetry**-Look ([STYLEGUIDE.md](docs/STYLEGUIDE.md)) mit lokal gebündelten WOFF2-Fonts (`Space Grotesk` & `JetBrains Mono`). Klick auf die Status-Pill (`ONLINE · XXms` / `OFFLINE` / `ERROR`) klappt Detaildaten (`Endpunkt`, `Service`, `Latenz`, `Letzter Check`) auf oder zu; bei `OFFLINE`/`ERROR` öffnet sich der Drawer automatisch mit Starthinweis.
   - **Track-Hero & Matching-Tracks-Liste:** Zeigt erkannte **Songtitel, Artist, Genre-Badge und lokal geproxtes Cover-Art** (`shazamio`-Audio-Fingerprinting mit iTunes-Fallback/Enrichment, bis zu 3 automatische Suchversuche bei ruhigen Intros + manuellem Re-Scan) bzw. den lesbaren Tab-Titel (via `activeTab`), **BPM** samt `--beat-duration`-Beat-Puls (`prefers-reduced-motion`-konform), **Tonart + Camelot-Code** (`1A`–`12B`, z. B. `A Minor · 8A`) und Konfidenz-Balken samt Tooltip. Wird der erkannte Song in `data/tracks.db` (oder dem Seed-Katalog) gefunden, zeigt das Popup die stabilen DB-Referenzwerte für BPM/Key an und **lockt** die Matching-Liste gegen Live-DSP-Schwankungen. Darunter liefert die intern scrollbare **Matching-Tracks-Card** (`0 %` Hintergrund-Traffic, on-demand via `POST /api/matches`) harmonisch & rhythmisch passende Empfehlungen inklusive **Shuffle-Button** für frische Vorschläge sowie lokal gebündelten, `https://`-Allowlist-validierten SVG-Plattform-Links für **Spotify**, **YouTube** und **SoundCloud**.
   - **Tab-Audio Capture & Live-VU-Meter:** Ein `24`-Segment-LED-VU-Meter (`-48..0 dBFS` in Cyan/Magenta/Yellow mit Peak-Hold) bezieht die Live-RMS-Werte über einen `chrome.runtime.connect`-Port direkt vom Offscreen-Graph – **nur solange das Popup geöffnet ist** (`0 %` Extra-CPU im Hintergrund). Ein Klick auf `[ REC TAB AUDIO ]` / `[ STOP CAPTURE ]` startet bzw. beendet das hörbare Audio-Passthrough sowie das `1.5 s`-Streaming (nahtloses Overlap-Discard-Resampling auf `22.05 kHz` via `AudioWorkletNode`, `OfflineAudioContext` und `crypto.randomUUID()`-Session an `POST /api/analyze` mit HPSS/`chroma_cqt`, kalibrierter Konfidenz und `StreamSmoother`).

---

## Hinweise zu Drittanbietern (Disclaimer)

- Chromaflow ist ein unabhängiges Open-Source-Projekt und steht in keiner Verbindung zu **Shazam**, **Apple / iTunes**, **Spotify**, **YouTube** oder **SoundCloud** (keine Partnerschaft, kein Sponsoring).
- Optionale Funktionen wie die akustische Track-Erkennung (`POST /api/identify`), der einmalige Katalog-Import (`scripts/import_tracks_db.py`) und ausgehende Plattform-Suchlinks nutzen externe Drittanbieter-Dienste bzw. öffentlich verfügbare Datensätze. Die Nutzung erfolgt eigenverantwortlich im Rahmen der jeweiligen Nutzungsbedingungen.

---

## Lizenz

- Der Quellcode dieses Projekts steht unter der [MIT-Lizenz](LICENSE).
- Die lokal gebündelten Schriftarten (`Space Grotesk`, `JetBrains Mono`) unter `extension/fonts/` unterliegen der [SIL Open Font License 1.1](extension/fonts/OFL.txt).
