# Changelog

All notable changes to **Chromaflow** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

---

## [1.0.0-rc.1] - 2026-12-01

### Added
- **DSP Audio Analysis Backend (`backend/`):**
  - FastAPI audio engine (`GET /health`, `POST /api/analyze`, `DELETE /api/sessions/{session_id}`) with sliding-window 10s ring buffer (`backend/buffer.py`), `asyncio.to_thread` offloading, and `asyncio.Semaphore` concurrency bounds.
  - Musical key detection (`backend/dsp/key_detector.py`) using HPSS (`librosa.effects.harmonic`), log-compressed `chroma_cqt`, and Temperley/Krumhansl-Schmuckler key profiles.
  - Tempo/BPM detection (`backend/dsp/tempo_detector.py`) with adaptive hop resolution, centered autocorrelation, log-normal tempo prior, and parabolic peak interpolation.
  - Stateful `StreamSmoother` (`backend/dsp/smoother.py`) with octave-lock, rolling median/EMA, breakdown hold, and 2-frame regime switching.
- **Hybrid Track Recognition & Cover Proxy (`backend/metadata/`):**
  - Acoustic fingerprinting (`shazamio`) with iTunes Search fallback/enrichment, 3-attempt upgrade state machine, and `regime_epoch` invalidation (`POST /api/identify`).
  - SSRF-hardened local album artwork proxy (`GET /api/cover/{cover_id}`) with strict HTTPS host allowlist, IP-literal blocking, redirect hop validation, `2 MiB` cap, and magic-byte verification (JPEG/PNG/WebP).
- **Harmonic Matching Engine (`backend/matching/`):**
  - Two-tier catalog (`data/tracks.db` read-only SQLite via `scripts/import_tracks_db.py` + built-in offline seed fallback) with `POST /api/matches`.
  - Camelot Wheel (`1A`–`12B`), `±3 %` & half/double-time BPM corridor, genre coherence, artist diversity, weighted Efraimidis–Spirakis shuffle, and allowlist-validated Spotify/YouTube/SoundCloud links.
- **Chromium Manifest V3 Extension (`extension/`):**
  - Ephemeral ES-module service worker (`background.js`), `chrome.offscreen` (`Reason.USER_MEDIA`) Web Audio passthrough (`audio_graph.js`), `AudioWorkletProcessor` PCM tap (`pcm_worklet.js`), seamless `gcd` overlap-discard resampling (`pcm_buffer.js`), and single-flight streaming dispatcher (`analysis_dispatcher.js`).
  - Cyberpunk / Dark Studio Telemetry popup UI (`380 × max 580 px`) with locally bundled OFL WOFF2 fonts (`Space Grotesk`, `JetBrains Mono`), 24-segment LED VU meter over `chrome.runtime.connect`, Camelot badges with `--beat-duration` pulse, readable tab title (`activeTab`), and instant-first-paint hydration from `chrome.storage.local`.
  - Redesigned Chroma Wave brand SVG (`extension/icons/logo.svg`) and reproducible Playwright PNG renderer (`scripts/render_icons.py`).
- **Tooling, CI/CD & Documentation:**
  - Environment doctor (`scripts/doctor.py`), dual-startup live smoke test (`scripts/smoke_test_server.py`), SemVer sync checker (`scripts/check_version_sync.py`), and 13 didactic concept documents (`docs/concepts/`).
  - GitHub Actions CI quality gate (`.github/workflows/ci.yml`), automated CVE dependency audit (`pip-audit`), and tag-driven Pre-release/Release pipeline (`.github/workflows/release.yml`, `.github/release.yml`).

### Security
- Strict CORS & active cross-origin mutation blocking (`HTTP 403`), `allow_credentials=False`, `10 MiB` streaming upload limit (`HTTP 413`), and hardened WAV header parser (`HTTP 400`).
- Optional fail-closed Chromium extension ID pinning (`CHROMAFLOW_ALLOWED_EXTENSION_IDS`), production OpenAPI/docs toggle (`CHROMAFLOW_ENABLE_DOCS` / `CHROMAFLOW_RELOAD=false`), and baseline response headers (`X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`).
- Least-privilege MV3 permissions (`tabCapture`, `offscreen`, `storage`, `activeTab`), zero `innerHTML`/eval sinks, and defense-in-depth URL allowlists.
