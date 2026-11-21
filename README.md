# Chromaflow

Real-time audio analysis browser extension (BPM, musical key & metadata) powered by a local Python FastAPI backend.

---

## Roadmap & Projektplan

Der detaillierte Umsetzungsplan in 30–45-Minuten-Etappen inklusive aktuellem Fortschritt ist hier hinterlegt:
- [Projekt- und Phasenplan](docs/PROJECT_PLAN.md)
- [Sicherheitskonzept & 3-Stufen-Checkliste](docs/SECURITY.md)
- [Popup Styleguide & Layout-Spezifikation](docs/STYLEGUIDE.md)

---

## Wissensspeicher & Konzepte (Didaktische Dokumentation)

Zu jedem Entwicklungsschritt und architektonischen Konzept existieren begleitende Dokumentationen mit Diagrammen und theoretischen Hintergründen:

- [Konzept 01: Networking, ASGI & CORS](docs/concepts/01_networking_asgi_cors.md) – WSGI vs. ASGI (Uvicorn), WSL2-Netzwerkbrücke (`0.0.0.0`) und Cross-Origin Resource Sharing.
- [Konzept 02: Digitale Audio-Grundlagen & PCM](docs/concepts/02_digital_audio_pcm_basics.md) – Sampling (Nyquist-Shannon), Bittiefe (Int16 vs. Float32), WAV/RIFF-Container und Mono-Downmixing.
- [Konzept 03: Fourier-Transformation, Chromagramme & Key Detection](docs/concepts/03_dsp_fourier_chroma_key.md) – STFT, 12-Klassen-Chromagramm, Temperley/Krumhansl-Schmuckler Key-Profile und zentrierte Kosinus-Ähnlichkeit.
- [Konzept 04: Tempo- & BPM-Erkennung (Onset-Envelope & Autokorrelation)](docs/concepts/04_dsp_tempo_onset_autocorrelation.md) – Transienten-Erkennung (SuperFlux), zentrierte Autokorrelation, Log-Normal-Tempo-Prior und parabolische Peak-Interpolation.
- [Konzept 05: Vereinheitlichte Analyse-Pipeline, Ringpuffer & Non-Blocking ASGI](docs/concepts/05_unified_pipeline_and_ring_buffer.md) – Analyse-Fassade (`ok`/`buffering`/`silent`), Sliding-Window-Ringpuffer, Session-Lifecycle (TTL/LRU) und `asyncio.to_thread`.
- [Konzept 06: Chromium Manifest V3 Architektur, Service Worker & Security by Design](docs/concepts/06_manifest_v3_architecture.md) – Ephemerer Service Worker, `chrome.runtime.onMessage`-Muster, `AbortController`, XSS-sicheres DOM-Rendering und Playwright-Chromium-E2E-Tests.
- [Konzept 07: Offscreen Documents, Tab-Audio-Capture & Web Audio Passthrough](docs/concepts/07_offscreen_tab_capture_passthrough.md) – `chrome.offscreen` (`Reason.USER_MEDIA`) mit Concurrency-Lock, synchrones `chrome.tabCapture.getMediaStreamId()`, Web-Audio-Passthrough (`AudioDestinationNode`) und Lifecycle-Reconciliation.
- [Konzept 08: AudioWorklet PCM-Abgriff, Sliding-Window-Ringpuffer & Streaming-Dispatcher](docs/concepts/08_audio_worklet_ring_buffer_dispatcher.md) – `AudioWorkletNode` mit `GainNode(0)`, dynamischer `5 s`-Ringpuffer, Anti-Aliasing-Resampling (`OfflineAudioContext` -> `22.05 kHz`), RIFF/WAVE-Encoding, UUID-Sessions und Backoff-Reconnect.

---

## Backend Entwicklung (WSL2)

### 1. Abhängigkeiten installieren
In WSL2 (Ubuntu):
```bash
pip install fastapi uvicorn httpx pytest numpy python-multipart librosa scipy playwright --break-system-packages
python3 -m playwright install chromium
sudo env HOME="$HOME" python3 -m playwright install-deps chromium
```

### 2. Bereitschaftscheck (Doctor)
Vor dem Arbeiten oder nach einem Rechnerwechsel kann mit folgendem Skript das gesamte Setup (WSL2, Python >= 3.10, installierte Pakete, Port 8000, Git-Synchronisation und Tests) validiert werden:
```bash
python3 scripts/doctor.py
# Nur Python- & Paketversionen schnell prüfen (ohne Git/Tests):
python3 scripts/doctor.py --versions
```

### 3. Backend starten
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
# oder direkt (ohne Auto-Reload z. B. mit CHROMAFLOW_RELOAD=false):
python3 backend/main.py
```
Das Backend ist nun unter `http://localhost:8000` sowohl in WSL2 als auch im Windows-Browser erreichbar.

> **Sicherheitshinweise:** Das Backend akzeptiert standardmäßig nur Anfragen von `localhost:8000` und `chrome-extension://`-Origins (ohne Credentials), blockiert fremde schreibende Cross-Origin-Requests (`HTTP 403`) und begrenzt Uploads auf **10 MiB** (`HTTP 413`) sowie Audio-Clips auf **30 s**. Details in [SECURITY.md](docs/SECURITY.md).

### 4. Tests ausführen
```bash
# Vollständige Suite (Backend + Extension Manifest + Chromium E2E via Playwright):
pytest -v

# Gezielt nur Backend- oder nur Extension-Tests:
pytest -v tests/backend
pytest -v tests/extension
```

### 5. Endpunkte
| Methode | Pfad | Beschreibung | Beispiel-Antwort |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Server-Status und Healthcheck | `{"status": "ok", "service": "chromaflow-backend"}` |
| `POST` | `/api/analyze` | Tonart- & Tempoanalyse von WAV-Chunks (Multipart oder Raw-Bytes; optional `?session_id=<id>&reset=false` für 10s-Ringpuffer) | `{"status": "ok", "bpm": 128.21, "key": "A Minor", "confidence": 0.7412, "duration": 5.0, "key_confidence": 0.7287, "bpm_confidence": 0.7537, "sample_rate": 44100, "session_id": null}` |
| `DELETE` | `/api/sessions/{session_id}` | Löscht den Ringpuffer einer aktiven Streaming-Session | `{"status": "cleared", "session_id": "tab-1"}` |

---

## Browser-Extension (Chromium / Brave)

Die Manifest-V3-Erweiterung liegt ohne Build-Schritt unter [`extension/`](extension/manifest.json) und kann direkt in jedem Chromium-Browser unter Windows geladen werden:

1. Öffne in Brave `brave://extensions` (bzw. `chrome://extensions` in Chrome/Edge).
2. Aktiviere oben rechts den **Entwicklermodus**.
3. Klicke auf **Entpackte Erweiterung laden** und wähle den WSL2-Ordner aus:
   ```text
   \\wsl.localhost\Ubuntu\home\<user>\<pfad-zu>\Chromaflow\extension
   ```
4. Öffne das Chromaflow-Popup in der Toolbar auf einem Tab mit Audio (z. B. YouTube oder SoundCloud):
   - **Toolbar-Badge:** `LIVE` (indigo = aktives Tab-Audio-Capture), sonst Health-Status: `OK` (grün = Backend erreichbar), `OFF` (rot = Backend offline/Timeout), `ERR` (orange = falscher Server/Vertragsfehler).
   - **Backend-Health-Anzeige:** Status-Badge, Ziel-Endpunkt (`http://localhost:8000/health`), Service-Name (`chromaflow-backend`), Latenz in `ms`, Uhrzeit des letzten Checks und **„Erneut prüfen“**-Button.
   - **Tab-Audio Capture & Passthrough:** Status-Badge (`Inaktiv` / `Aktiv`), Quell-Tab, Sample-Rate & Kanäle, Passthrough-Status (`Aktiv (Hörbar)`) sowie Button **„Tab-Audio starten“** / **„Capture stoppen“**. Das Audio läuft im unsichtbaren Offscreen-Dokument weiter, auch wenn das Popup geschlossen wird.
   - **Live-Analyse & Streaming-Dispatcher:** Ein `AudioWorkletNode` greift Mono-PCM im Audio-Thread ab, puffert ein dynamisches `5 s`-Fenster (inkl. `96 kHz`), rechnet Analyse-Chunks per `OfflineAudioContext` auf `22.05 kHz` herunter und streamt alle `1.5 s` als 16-Bit-WAV mit zufälliger `crypto.randomUUID()`-Session-ID an `POST /api/analyze` (inkl. Exponential-Backoff-Reconnect bei `503`/Offline und Session-Cleanup per `DELETE`). Das Popup zeigt Status (`Bereit`, `Puffert…`, `Aktiv`, `Stille`, `Reconnect…`, `Fehler`), BPM, Tonart (Key), Konfidenz und Fensterdauer live an.
