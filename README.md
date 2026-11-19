# Chromaflow

Real-time audio analysis browser extension (BPM, musical key & metadata) powered by a local Python FastAPI backend.

---

## Roadmap & Projektplan

Der detaillierte Umsetzungsplan in 30–45-Minuten-Etappen inklusive aktuellem Fortschritt ist hier hinterlegt:
- [Projekt- und Phasenplan](docs/PROJECT_PLAN.md)
- [Sicherheitskonzept & 3-Stufen-Checkliste](docs/SECURITY.md)

---

## Wissensspeicher & Konzepte (Didaktische Dokumentation)

Zu jedem Entwicklungsschritt und architektonischen Konzept existieren begleitende Dokumentationen mit Diagrammen und theoretischen Hintergründen:

- [Konzept 01: Networking, ASGI & CORS](docs/concepts/01_networking_asgi_cors.md) – WSGI vs. ASGI (Uvicorn), WSL2-Netzwerkbrücke (`0.0.0.0`) und Cross-Origin Resource Sharing.
- [Konzept 02: Digitale Audio-Grundlagen & PCM](docs/concepts/02_digital_audio_pcm_basics.md) – Sampling (Nyquist-Shannon), Bittiefe (Int16 vs. Float32), WAV/RIFF-Container und Mono-Downmixing.
- [Konzept 03: Fourier-Transformation, Chromagramme & Key Detection](docs/concepts/03_dsp_fourier_chroma_key.md) – STFT, 12-Klassen-Chromagramm, Temperley/Krumhansl-Schmuckler Key-Profile und zentrierte Kosinus-Ähnlichkeit.
- [Konzept 04: Tempo- & BPM-Erkennung (Onset-Envelope & Autokorrelation)](docs/concepts/04_dsp_tempo_onset_autocorrelation.md) – Transienten-Erkennung (SuperFlux), zentrierte Autokorrelation, Log-Normal-Tempo-Prior und parabolische Peak-Interpolation.
- [Konzept 05: Vereinheitlichte Analyse-Pipeline, Ringpuffer & Non-Blocking ASGI](docs/concepts/05_unified_pipeline_and_ring_buffer.md) – Analyse-Fassade (`ok`/`buffering`/`silent`), Sliding-Window-Ringpuffer, Session-Lifecycle (TTL/LRU) und `asyncio.to_thread`.

---

## Backend Entwicklung (WSL2)

### 1. Abhängigkeiten installieren
In WSL2 (Ubuntu):
```bash
pip install fastapi uvicorn httpx pytest numpy python-multipart librosa scipy --break-system-packages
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
pytest -v backend/tests
```

### 5. Endpunkte
| Methode | Pfad | Beschreibung | Beispiel-Antwort |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Server-Status und Healthcheck | `{"status": "ok", "service": "chromaflow-backend"}` |
| `POST` | `/api/analyze` | Tonart- & Tempoanalyse von WAV-Chunks (Multipart oder Raw-Bytes; optional `?session_id=<id>&reset=false` für 10s-Ringpuffer) | `{"status": "ok", "bpm": 128.21, "key": "A Minor", "confidence": 0.7412, "duration": 5.0, "key_confidence": 0.7287, "bpm_confidence": 0.7537, "sample_rate": 44100, "session_id": null}` |
| `DELETE` | `/api/sessions/{session_id}` | Löscht den Ringpuffer einer aktiven Streaming-Session | `{"status": "cleared", "session_id": "tab-1"}` |


