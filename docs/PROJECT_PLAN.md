# Chromaflow: Projekt- und Phasenplan

Chromaflow ist eine universelle Chromium-Erweiterung (Manifest V3), die Audio direkt aus Browser-Tabs abgreift, an ein lokales Python-Backend (FastAPI) sendet und dort musikalische Eigenschaften wie BPM (Tempo) und Tonart (Key) via Digital Signal Processing (Librosa/NumPy) in Echtzeit bzw. Streaming-Intervallen analysiert.

Dieses Dokument dient als zentrale Roadmap für die Entwicklung. Jede Etappe ist in **überschaubare 30–45-Minuten-Einheiten** geschnitten und trennt strikt **Backend** von **Frontend**.

---

## Architektur-Überblick

```mermaid
flowchart LR
    subgraph Browser ["Browser (Brave / Chromium)"]
        direction TB
        Tab["Audio Tab\n(YouTube / SoundCloud)"]
        SW["Service Worker\n(background.js)"]
        Offscreen["Offscreen Document\n(AudioContext / TabCapture)"]
        Popup["Popup UI\n(BPM / Key Display)"]

        Tab -->|"chrome.tabCapture"| Offscreen
        SW <-->|"chrome.runtime"| Offscreen
        SW <-->|"chrome.runtime"| Popup
    end

    subgraph Backend ["Lokales Backend (WSL2: Ubuntu)"]
        direction TB
        API["FastAPI App\n(0.0.0.0:8000)"]
        DSP_Key["Key Detection\n(STFT / Chromagramm)"]
        DSP_BPM["BPM Detection\n(Onset / Beat Tracking)"]

        API --> DSP_Key
        API --> DSP_BPM
    end

    Offscreen -->|"HTTP POST / Audio-Chunks"| API
    API -->|"JSON: {bpm, key, confidence}"| Offscreen
```

---

## Phasen-Roadmap & Fortschritt

### Phase 1: Backend Foundation & DSP Core (Python & FastAPI)
Das Backend läuft nativ in WSL2, bindet an `0.0.0.0:8000` und analysiert Audio über mathematische Algorithmen.

- [x] **Etappe 1.1: Projektstruktur, FastAPI-Skelett & Healthcheck** *(ca. 30 Min.)*
  - FastAPI mit ASGI/Uvicorn, CORS-Middleware für Browser-Extensions.
  - Endpunkt `GET /health`.
  - Automatisierte Pytest-Suite ([test_api.py](../tests/backend/test_api.py)).
  - Konzept-Dokument: [01_networking_asgi_cors.md](concepts/01_networking_asgi_cors.md).

- [x] **Tooling: Arbeitsplatz- & Multi-Device Bereitschaft ("Doctor")**
  - Diagnose-Skript [scripts/doctor.py](../scripts/doctor.py) zur Prüfung von WSL2, Python, Dependencies, Port 8000, Git-Sync und Tests.
  - Antigravity Workspace-Skill `.agents/skills/doctor/` für automatische Bereitstellung auf jedem Rechner.

- [x] **Etappe 1.2: Audio-Ingestion & Synthetische Audio-Testsuite** *(ca. 40 Min.)*
  - Didaktik: PCM-Grundlagen, Sampleraten (44.1 kHz, 22.05 kHz), Bittiefe (Float32 vs Int16), Sinus-Synthese.
  - Hilfsmodul zur mathematischen Tongenerierung für reproduzierbare Tests ([synth.py](../backend/synth.py)).
  - Endpunkt `POST /api/analyze` für Audio-Payloads (WAV/Bytes) mit Validierung von Audio-Metadaten ([audio.py](../backend/audio.py)).
  - Konzept-Dokument: [02_digital_audio_pcm_basics.md](concepts/02_digital_audio_pcm_basics.md).

- [x] **Etappe 1.3: DSP Key Detection (Tonarterkennung)** *(ca. 45 Min.)*
  - Didaktik: Short-Time Fourier Transform (STFT), Chromagramme (12 Tonklassen), Krumhansl-Schmuckler / Temperley Key-Profile, Kosinus-Ähnlichkeit.
  - Modul [key_detector.py](../backend/dsp/key_detector.py).
  - Erkennung von Grundton (Tonic) und Tongeschlecht (Major/Minor) mit Konfidenzwert.
  - Tests mit synthetischen Akkorden ([test_key_detector.py](../tests/backend/test_key_detector.py)).
  - Konzept-Dokument: [03_dsp_fourier_chroma_key.md](concepts/03_dsp_fourier_chroma_key.md).

- [x] **Etappe 1.4: DSP Tempo & BPM Detection** *(ca. 45 Min.)*
  - Didaktik: Onset-Strength-Envelope (SuperFlux), Transienten-Erkennung, zentrierte Autokorrelation, Log-Normal-Tempo-Prior & parabolische Interpolation.
  - Modul [tempo_detector.py](../backend/dsp/tempo_detector.py).
  - BPM-Erkennung für Audioschnitte (5–10s Fenster, mind. 2s).
  - Tests mit synthetischen Click-Tracks (120 BPM, 140 BPM u. a.) ([test_tempo_detector.py](../tests/backend/test_tempo_detector.py)).
  - Konzept-Dokument: [04_dsp_tempo_onset_autocorrelation.md](concepts/04_dsp_tempo_onset_autocorrelation.md).

- [x] **Etappe 1.5: Vereinheitlichter Analyse-Endpunkt & Pufferlogik** *(ca. 35 Min.)*
  - Vereinheitlichte DSP-Fassade ([analyzer.py](../backend/dsp/analyzer.py)), Sliding-Window-Ringpuffer & Session-Manager ([buffer.py](../backend/buffer.py)) sowie Pydantic-Verträge ([schemas.py](../backend/schemas.py)).
  - Vollständige Verknüpfung von Key & BPM in `POST /api/analyze` (inkl. `session_id`, `reset`, `DELETE /api/sessions/{session_id}` und `asyncio.to_thread`).
  - JSON-Schnittstellenvertrag: `status` (`"ok"`, `"buffering"`, `"silent"`), `bpm`, `key`, `confidence`, `duration` sowie `key_confidence`, `bpm_confidence`, `sample_rate`, `session_id`.
  - Ringpuffer-Unit-Tests ([test_buffer.py](../tests/backend/test_buffer.py)) & Backend-Integrationstests ([test_analyze_integration.py](../tests/backend/test_analyze_integration.py)).
  - Konzept-Dokument: [05_unified_pipeline_and_ring_buffer.md](concepts/05_unified_pipeline_and_ring_buffer.md).

- [x] **Etappe 1.6: Backend-Basishärtung & Security-Checkliste** *(ca. 25 Min.)*
  - CORS-Restriktion (nur `localhost:8000` & gültige `chrome-extension://`-IDs, `allow_credentials=False`) sowie aktiver Cross-Origin-Guard (`403`) in [main.py](../backend/main.py).
  - Gestreamtes `10 MiB`-Upload-Limit (`HTTP 413`), Concurrency-Limit (`asyncio.Semaphore(4)`), Security-Header (`nosniff`, `no-store`) und `CHROMAFLOW_RELOAD`-Flag.
  - Gehärteter WAV-Parser in [audio.py](../backend/audio.py) (Header-Prüfung vor `readframes`, Frame-Alignment-Checks, `MAX_DURATION_SEC = 30.0`).
  - Security-Regressionstests ([test_security.py](../tests/backend/test_security.py)) & 3-Stufen-Sicherheitsplan ([SECURITY.md](SECURITY.md)).

---

### Phase 2: Frontend (Chromium Manifest V3 Extension)
Die Erweiterung greift den Tab-Sound ab und sendet gepufferte Audio-Snippets an das lokale WSL2-Backend.

- [x] **Etappe 2.1: Extension Skeleton & Manifest V3** *(ca. 30 Min.)*
  - Manifest V3 Architektur ([manifest.json](../extension/manifest.json); Permissions `tabCapture`, `offscreen`, `storage`; minimale `host_permissions` nur für `http://localhost:8000/*`).
  - Ephemerer ES-Module Service Worker ([background.js](../extension/background.js)), geteilte Konstanten ([config.js](../extension/shared/config.js)) und XSS-/CSP-konformes Popup ([popup.html](../extension/popup.html), [popup.js](../extension/popup.js), [popup.css](../extension/popup.css)).
  - Statusanzeige inkl. Latenz, Badge (`OK`/`OFF`/`ERR`) und Storage-Caching für `GET http://localhost:8000/health`.
  - Statische/Vertrags-Tests ([test_manifest.py](../tests/extension/test_manifest.py)) & echte Chromium-Playwright-E2E-Tests ([test_e2e.py](../tests/extension/test_e2e.py)).
  - Konzept-Dokument: [06_manifest_v3_architecture.md](concepts/06_manifest_v3_architecture.md).

- [x] **Etappe 2.2: Audio-Capture & Offscreen Document Setup** *(ca. 45 Min.)*
  - Offscreen Document (`Reason.USER_MEDIA`) mit Concurrency-Lock & Lifecycle-Cleanup ([offscreen.html](../extension/offscreen.html), [offscreen.js](../extension/offscreen.js), [background.js](../extension/background.js)).
  - Synchroner `chrome.tabCapture.getMediaStreamId()`-Aufruf im Popup-Click-Handler ([popup.js](../extension/popup.js)) samt `LIVE`-Badge und State-Reconciliation bei Tab-Schließung.
  - Web-Audio-Passthrough via `AudioDestinationNode` und vorbereitender `AnalyserNode`-Abgriff ([audio_graph.js](../extension/offscreen/audio_graph.js)), damit Tab-Audio hörbar bleibt.
  - Erweiterte CSP-/Vertrags-Checks ([test_manifest.py](../tests/extension/test_manifest.py)) & Chromium-E2E-Tests für Offscreen-Lifecycle und echten Web-Audio-Signalfluss ([test_e2e.py](../tests/extension/test_e2e.py)).
  - Konzept-Dokument: [07_offscreen_tab_capture_passthrough.md](concepts/07_offscreen_tab_capture_passthrough.md).

- [x] **Etappe 2.3: Audio-Sampling, Pufferung & Dispatcher** *(ca. 45 Min.)*
  - `AudioWorkletProcessor` ([pcm_worklet.js](../extension/offscreen/pcm_worklet.js)) für Mono-Downmix & Transferable-4096-Batches parallel zum hörbaren Passthrough ([audio_graph.js](../extension/offscreen/audio_graph.js)).
  - Dynamischer 5s-Sliding-Window-Ringpuffer, Anti-Aliasing-Resampling auf `22.05 kHz` (`OfflineAudioContext`) & 16-Bit-RIFF/WAVE-Encoder ([pcm_buffer.js](../extension/offscreen/pcm_buffer.js)).
  - Single-Flight-Dispatcher zu `POST /api/analyze` & `DELETE /api/sessions/{id}` mit `crypto.randomUUID()`, HTTP-`400`/`403`/`413`/`503`-Klassifizierung, lokalem `10 MiB`-Guard & Exponential-Backoff-Reconnect ([analysis_dispatcher.js](../extension/offscreen/analysis_dispatcher.js)).
  - MV3-State-Synchronisation (`offscreen.js` -> `background.js` mit Stale-Guard -> `chrome.storage.local`) & XSS-sichere Live-Analyse-Anzeige im Popup ([popup.html](../extension/popup.html), [popup.js](../extension/popup.js), [popup.css](../extension/popup.css)).
  - Statische/Vertrags-Checks ([test_manifest.py](../tests/extension/test_manifest.py)) & Chromium-E2E-Tests ([test_e2e.py](../tests/extension/test_e2e.py)).
  - Konzept-Dokument: [08_audio_worklet_ring_buffer_dispatcher.md](concepts/08_audio_worklet_ring_buffer_dispatcher.md).

- [x] **Etappe 2.4: Popup UI, Live-Anzeige & State Management** *(ca. 45 Min.)*
  - Umsetzung des **Cyberpunk / Dark Studio Telemetry**-Layouts gemäß [STYLEGUIDE.md](STYLEGUIDE.md) (`380 × max 580 px`, lokal gebündelte OFL-WOFF2-Fonts `Space Grotesk` + `JetBrains Mono` in `extension/fonts/` samt `tabular-nums`).
  - Kompakter Header mit klickbarer Backend-Status-Pill (`● ONLINE · 4ms`) & automatisch/manuell schaltbarem Diagnose-Drawer; Track-Hero-Karte mit BPM + `--beat-duration`-Puls (`prefers-reduced-motion`-konform), Key inkl. Camelot-Code ([camelot.js](../extension/shared/camelot.js)) & Konfidenz-Balken samt Tooltip ([popup.html](../extension/popup.html), [popup.css](../extension/popup.css), [popup.js](../extension/popup.js)).
  - Capture-Karte mit 24-Segment-LED-Studio-VU-Meter ([vu_meter.js](../extension/shared/vu_meter.js)) über `chrome.runtime.connect`-Port (`chromaflow:vu-meter` in [offscreen.js](../extension/offscreen.js), 0 % Extra-CPU im Hintergrund), `[ REC TAB AUDIO ]` / `[ STOP CAPTURE ]` sowie Harmonic-Match-Vorschau (Camelot-Nachbarn & `±3 %` BPM) als Brücke zu Phase 4.
  - Persistenter Status via `chrome.storage.local`, XSS-freie DOM-Tests & Playwright-E2E-Verifikation ([test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py)) sowie Konzept-Dokument [09_popup_ui_state_and_vu_telemetry.md](concepts/09_popup_ui_state_and_vu_telemetry.md).

---

### Phase 3: Live-Audio-Validierung & Optimierung

- [x] **Etappe 3.1: Live-Audio-Validierung & Toleranzoptimierung** *(ca. 45 Min.)*
  - Nahtlose Chunk-Übergänge ohne Resampling-Randartefakte via `gcd`-Overlap-Discard-Resampling (`25 ms`-Kontext) in [pcm_buffer.js](../extension/offscreen/pcm_buffer.js), [analysis_dispatcher.js](../extension/offscreen/analysis_dispatcher.js) und [config.js](../extension/shared/config.js).
  - DSP-Tuning auf reale Musik: HPSS (`librosa.effects.harmonic`) + logarithmisches `chroma_cqt` mit Log-Kompression in [key_detector.py](../backend/dsp/key_detector.py), adaptive Hop-Auflösung (`~11.6 ms`) in [tempo_detector.py](../backend/dsp/tempo_detector.py) sowie realistische Margin-/Peak-SNR-Confidence-Kalibrierung.
  - Zeitliche Glättung & Hysterese pro Session ([smoother.py](../backend/dsp/smoother.py) `StreamSmoother` mit Oktav-Lock, Rolling Median/EMA, Breakdown-Hold & 2-Frame-Regime-Switch in [buffer.py](../backend/buffer.py) und [main.py](../backend/main.py)).
  - Realistische Test-Generatoren ([synth.py](../backend/synth.py)), automatisierte Tests ([test_smoother.py](../tests/backend/test_smoother.py), [test_dsp_realistic.py](../tests/backend/test_dsp_realistic.py), Overlap-Discard-E2E in [test_e2e.py](../tests/extension/test_e2e.py)) sowie Konzept-Dokument [10_live_audio_hpss_cqt_smoothing_and_resampling.md](concepts/10_live_audio_hpss_cqt_smoothing_and_resampling.md) & manueller Live-Prüfplan für YouTube/SoundCloud.

---

### Phase 4: Track-Erkennung & Matching-Engine

- [x] **Etappe 4.1: Track-Erkennung & Metadaten-Anreicherung** *(ca. 45 Min.)*
  - Hybride Track-Erkennung aus dem aktiven Session-Ringpuffer (`POST /api/identify` mit `shazamio` primär + `iTunes Search API`-Fallback/Enrichment & False-Positive-Schutz in [backend/metadata/](../backend/metadata/)), inklusive 3-Versuche-Upgrade-State-Machine für ruhige Passagen, `regime_epoch`-Invalidierung ([smoother.py](../backend/dsp/smoother.py), [buffer.py](../backend/buffer.py)) und manuellem Re-Scan (`#identify-btn`).
  - SSRF-freier, lokal gecachter Backend-Cover-Proxy (`GET /api/cover/{cover_id}` in [cover_proxy.py](../backend/metadata/cover_proxy.py) mit strikter HTTPS-Host-Allowlist & Magic-Byte-Prüfung) sowie entkoppelter Extension-Controller ([track_recognizer.js](../extension/offscreen/track_recognizer.js), [offscreen.js](../extension/offscreen.js), [background.js](../extension/background.js), [popup.js](../extension/popup.js)).
  - Umsetzung von **IDEA-01** (lesbarer Original-Tab-Titel via `"activeTab"` im Hero-Subtitel, schlanke Capture-Telemetriezeile), automatisierte Tests ([test_metadata.py](../tests/backend/test_metadata.py), [test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py)) und Konzept-Dokument [11_audio_fingerprinting_metadata_and_cover_proxy.md](concepts/11_audio_fingerprinting_metadata_and_cover_proxy.md).

- [x] **Etappe 4.2: Matching-Tracks-Engine & Plattform-Links** *(ca. 45 Min.)*
  - 2-Stufen-Track-Katalog mit indizierter lokaler Read-Only-SQLite-Datenbank (`data/tracks.db`, ~77k deduplizierte Tracks inkl. `title_norm`-Index via [import_tracks_db.py](../scripts/import_tracks_db.py)) und eingebautem Offline-/CI-Seed-Fallback ([seed_catalog.json](../backend/matching/seed_catalog.json), [catalog.py](../backend/matching/catalog.py)).
  - Multi-Faktor-Scoring-Engine & Catalog-Track-Anker (`POST /api/matches` in [main.py](../backend/main.py), [engine.py](../backend/matching/engine.py), [camelot.py](../backend/matching/camelot.py), [schemas.py](../backend/schemas.py)) für Camelot-Kompatibilität, BPM-Korridor (`±3 %`, erweitert & Half-/Double-Time), Genre-Kohärenz, Self-Match-Ausschluss, Artist-Diversität und gewichtetem Shuffle.
  - On-demand, intern scrollbare Matching-Tracks-Liste mit Anti-Zappel-Lock & stabilen DB-Hero-Referenzwerten (`0 %` Hintergrund-Traffic, `<= 580 px` Popup-Höhe) inklusive Shuffle-Button, `32×32 px` Camelot-Kacheln sowie doppelt `https://`-Allowlist-validierten lokalen inline-SVG-Plattform-Icons für Spotify, YouTube und SoundCloud ([platform_links.js](../extension/shared/platform_links.js), [match_client.js](../extension/shared/match_client.js), [popup.html](../extension/popup.html), [popup.css](../extension/popup.css), [popup.js](../extension/popup.js)).
  - Automatisierte Tests ([test_matching.py](../tests/backend/test_matching.py), [test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py), [smoke_test_server.py](../scripts/smoke_test_server.py)) sowie Konzept-Dokument [12_harmonic_matching_engine_and_platform_links.md](concepts/12_harmonic_matching_engine_and_platform_links.md).

---

### Phase 5: Finales Security-Hardening, Dokumentation & Release

- [x] **Etappe 5.1: Finale Dokumentation, Security-Hardening & Release-Check** *(ca. 35 Min.)*
  - Vollständige [README.md](../README.md), [CHANGELOG.md](../CHANGELOG.md) (*Keep a Changelog*), [SECURITY.md](../SECURITY.md) & Konzept-Dokument [13_security_hardening_ci_cd_and_release.md](concepts/13_security_hardening_ci_cd_and_release.md).
  - Produktions-Hardening in [main.py](../backend/main.py) (`create_app()`-Factory, Fail-Closed `CHROMAFLOW_ALLOWED_EXTENSION_IDS`-Pinning, `CHROMAFLOW_ENABLE_DOCS` / `CHROMAFLOW_RELOAD=false`, `Referrer-Policy` / `X-Frame-Options`), `pip-audit` in [requirements-dev.txt](../requirements-dev.txt) & [doctor.py](../scripts/doctor.py), WSL2-Firewall-Checkliste in [docs/SECURITY.md](SECURITY.md) sowie Instant-First-Paint-Popup-Hydration in [popup.js](../extension/popup.js).
  - Profi-CI/CD & Release-Pipeline ([ci.yml](../.github/workflows/ci.yml), [release.yml](../.github/workflows/release.yml), [.github/release.yml](../.github/release.yml)) samt AST-basiertem SemVer-Sync-Check ([check_version_sync.py](../scripts/check_version_sync.py), [test_version_sync.py](../tests/test_version_sync.py)) und Vorbereitung auf Pre-Release `v1.0.0-rc.1` (`manifest.json` `version: "1.0.0"`, `version_name: "1.0.0-rc.1"`).
  - Umfassendes OWASP-/CWE-Security-Audit & finaler Testlauf aller Testsuiten (`test_security.py`, `test_manifest.py`, `test_e2e.py`, `smoke_test_server.py`, `doctor.py`).

---

## Release- & Packaging-Strategie (ab Phase 5)

Alle Zielgruppen werden nach gängigen Open-Source-/Produktions-Standards aus **einem gemeinsamen Repository** über GitHub Releases (Git-Tag `vX.Y.Z`) und automatisierte GitHub Actions bedient:

| Zielgruppe | Release-Asset / Kanal | Inhalt & Installations-README |
| :--- | :--- | :--- |
| **Entwickler & lokale Nutzer (`v1.0`)** | `Source code (zip/tar.gz)` *(automatisch durch GitHub)* | Vollständiges Repository inkl. Haupt-`README.md`, `CHANGELOG.md`, `backend/`, `extension/`, Tests, Konzept-Docs & `doctor.py` (Backend + Extension gemeinsam lokal betreiben) |
| **Browser-Nutzer (Remote ab `IDEA-03`)** | `chromaflow-extension-chromium-vX.Y.Z.zip` *(ab `IDEA-03`)* | Reiner Ordner `extension/` + kompakte `README_INSTALL.md` für die Verbindung zu einem Remote-/Homeserver-Backend |
| **Homeserver (`IDEA-03`)** | Container-Image auf `ghcr.io/<user>/chromaflow-backend` (`:X.Y.Z`, `:X.Y`, `:latest`) + `chromaflow-docker-vX.Y.Z.zip` | `docker-compose.yml`, `.env.example` + eigene `README_DOCKER.md` (Setup für Docker, `CHROMAFLOW_API_KEY` & Cloudflare Tunnel) |
| **Desktop-App (`IDEA-04`)** | `chromaflow-desktop-windows-x64-vX.Y.Z.msi` & `chromaflow-desktop-linux-x64-vX.Y.Z.AppImage` | Native Windows- & Linux-Installer inkl. kurzer `README_DESKTOP.md` / Release-Installationshinweise |

- **Verbindliche Profi-Release-Standards:**
  1. **SemVer & Versions-Sync:** Git-Tag (`vX.Y.Z`), `extension/manifest.json` (`version`) und `backend/main.py` (`version`) werden automatisiert auf exakte Übereinstimmung geprüft.
  2. **Conventional Commits → `CHANGELOG.md` & Release Notes:** Automatische Kategorisierung (*Features*, *Bugfixes*, *Security*, *Docs*) via `.github/release.yml` plus gepflegtem `CHANGELOG.md` (*Keep a Changelog*).
  3. **CI Quality Gate & reproduzierbare Builds:** Kein manuelles lokales Zippen — `.github/workflows/ci.yml` prüft jeden Push/PR, `.github/workflows/release.yml` baut Pakete erst nach 100 % grüner Testsuite und legt stets `SHA256SUMS.txt` bei.
  4. **Pre-Release vor Final-Release:** Vor stabilem `v1.0.0` läuft mindestens ein Release Candidate (`v1.0.0-rc.1` als GitHub *Pre-release*) für erste Praxistests vor dem stabilen Release.
  5. **Optionale Erweiterung:** Falls Komponenten später stark asynchron weiterentwickelt werden, lassen sich zusätzlich getrennte Tag-Präfixe (`extension-v*`, `backend-v*`, `desktop-v*`) für gezielte Teil-Builds ergänzen.

---

## Ideen-Backlog & Someday / Maybe

Ausgearbeitete Feature- und UX-Ideen außerhalb der verbindlichen Phasen-Checkliste werden strukturiert in [BACKLOG.md](BACKLOG.md) gepflegt und interaktiv über den Skill [backlog/SKILL.md](../.agents/skills/backlog/SKILL.md) erarbeitet.
