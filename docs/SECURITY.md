# Chromaflow Sicherheitskonzept & 3-Stufen-Checkliste

Dieses Dokument bündelt alle Sicherheitsmaßnahmen für das lokale FastAPI-Backend, die Chromium-Extension (Manifest V3) sowie die WSL2-Netzwerkbrücke. Die Umsetzung folgt einem **3-Stufen-Hybridplan**: akute Backend-Schutzplanken vor Phase 2, *Security by Design* beim Bau der Extension und ein abschließendes Audit-Gate vor dem Release.

---

## Bedrohungsmodell (Kurzüberblick)

- **Kein Remote Code Execution (RCE) im Backend-Code:** Die Audio-Pipeline nutzt keine Shell-Aufrufe, keine `eval`/`exec`-Konstrukte, kein `pickle`, kein SQL und keine Dateisystem-Schreibzugriffe.
- **Primäre Risiken bei lokal laufenden Dev-/Audio-Backends:**
  1. **Cross-Origin-Zugriff auf `localhost:8000` (CSRF / Drive-by):** Fremde Webseiten in anderen Browser-Tabs könnten ohne strikte CORS- & Origin-Prüfung lokale Analyse- oder Session-Requests auslösen.
  2. **Memory-/CPU-DoS:** Unbegrenzte Uploads, manipulierte WAV-Header oder ungebremste Parallelanfragen könnten Arbeitsspeicher und CPU erschöpfen.
  3. **Netzwerk-Exposition (`0.0.0.0:8000`):** Im WSL2-Mirrored-Networking-Mode oder bei offenen Windows-Firewall-Regeln könnte Port `8000` ins lokale Netzwerk ragen.
  4. **Extension-Risiken (Phase 2):** Übermäßige `host_permissions` oder unsicheres DOM-Rendering im Popup (`innerHTML`).

---

## Stufe 1: Backend-Basishärtung (Etappe 1.6 – abgeschlossen)

- [x] **Strikte CORS-Allowlist & `allow_credentials=False`** ([main.py](../backend/main.py))
  - Nur `http://localhost:8000`, `http://127.0.0.1:8000` sowie gültige 32-Zeichen-Chromium-Extensions (`^chrome-extension://[a-p]{32}$`) sind zugelassen.
- [x] **Aktiver Cross-Origin-Guard für schreibende Methoden (`POST`, `PUT`, `PATCH`, `DELETE`)** ([main.py](../backend/main.py))
  - Requests mit nicht erlaubtem `Origin`-Header (z. B. `https://evil.example` oder `null`) werden direkt mit **HTTP 403** blockiert – auch bei sogenannten *Simple Requests* ohne Browser-Preflight.
- [x] **Gestreamtes Upload-Limit (`10 MiB` → HTTP 413)** ([main.py](../backend/main.py))
  - Prüft sowohl `Content-Length` vorab (inkl. `64 KiB` Multipart-Overhead; ungültige Header → **HTTP 400**) als auch das blockweise Lesen von Multipart- und Raw-Bodies.
- [x] **Gehärteter WAV-Parser** ([audio.py](../backend/audio.py))
  - Validiert `channels`, `sample_width`, `sample_rate` und `MAX_DURATION_SEC = 30.0` **vor** `wf.readframes(...)`.
  - Fängt `(wave.Error, EOFError)` sauber ab und prüft Frame-Byte-Alignment sowie Übereinstimmung von `actual_frames == declared_frames` → kein HTTP-500-Absturz mehr bei abgeschnittenen Dateien.
- [x] **Concurrency-Begrenzung (`asyncio.Semaphore(4)`)** ([main.py](../backend/main.py))
  - Deckelt parallele CPU-intensive Librosa-Analysen pro Event-Loop.
- [x] **HTTP-Security-Header & konfigurierbarer Reloader** ([main.py](../backend/main.py))
  - Setzt `X-Content-Type-Options: nosniff` und `Cache-Control: no-store` auf alle API-Antworten.
  - `CHROMAFLOW_RELOAD=false` deaktiviert den Entwicklungs-Reloader beim direkten Start via `python3 backend/main.py`.
- [x] **Automatisierte Security-Regressionstests & Live-Prüfung** ([test_security.py](../tests/backend/test_security.py), [smoke_test_server.py](../scripts/smoke_test_server.py))

---

## Stufe 2: Extension-Sicherheit in Phase 2 (*Security by Design*)

- [x] **Etappe 2.1 – Minimale Manifest-V3-Berechtigungen:** `host_permissions` strikt auf `http://localhost:8000/*` beschränken (kein `<all_urls>`), nur benötigte Permissions (`tabCapture`, `offscreen`, `storage`) ([manifest.json](../extension/manifest.json), [test_manifest.py](../tests/extension/test_manifest.py)).
- [x] **Etappe 2.3 – Sichere Session-IDs & Fehlerbehandlung:** Kryptografisch zufällige `session_id` via `crypto.randomUUID()` im Arbeitsspeicher des Offscreen Documents (keine Persistenz in `chrome.storage.local`); sauberes Handling von HTTP `400`, `403`, `413`, `503` und lokalem Upload-Limit-Guard im Dispatcher ([analysis_dispatcher.js](../extension/offscreen/analysis_dispatcher.js), [test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py)).
- [x] **Etappe 2.4 – XSS-sicheres Popup UI & Port-Guard:** Ausschließlich `textContent`, `dataset.*`, `setAttribute(...)` und `document.createElement(...)` statt `innerHTML`; lokale OFL-WOFF2-Fonts unter `extension/fonts/` ohne externe URLs (strikte MV3-CSP) sowie `port.sender?.id === chrome.runtime.id`-Prüfung am VU-Meter-Connect-Port ([popup.html](../extension/popup.html), [popup.css](../extension/popup.css), [popup.js](../extension/popup.js), [offscreen.js](../extension/offscreen.js), [test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py)).
- [x] **Etappe 4.1 – Least-Privilege `"activeTab"` & SSRF-freier Cover-Proxy:** Erweiterung nutzt gezielt `"activeTab"` (strikt kein `"tabs"`) für temporären Tab-Titel-Abruf inkl. `chrome.tabs.onUpdated` nur auf dem aktiven Capture-Tab ohne Persistenz nach Capture-Ende ([manifest.json](../extension/manifest.json), [background.js](../extension/background.js)); Cover-Thumbnails laufen über opake 24-Hex-Tokens (`/api/cover/{cover_id}`) gegen eine strikte HTTPS-Host-Allowlist (`*.mzstatic.com`, `*.shazam.com`) ohne IP-Literale, ohne unvalidierte Redirects, mit `2 MiB`-Limit und Magic-Byte-Validierung (JPEG/PNG/WebP) ([cover_proxy.py](../backend/metadata/cover_proxy.py), [test_metadata.py](../tests/backend/test_metadata.py)).
- [x] **Etappe 4.2 – Read-Only SQLite & Defense-in-Depth Plattform-Links:** Die lokale Track-Datenbank (`data/tracks.db`, gitignored) wird vom Backend strikt im Read-Only-Modus (`?mode=ro`) mit parametrisierten SQL-Queries (`?`-Platzhalter, keine String-Interpolation) gelesen ([catalog.py](../backend/matching/catalog.py)); Spotify-, YouTube- und SoundCloud-Links werden doppelt (Backend [links.py](../backend/matching/links.py) + Frontend [platform_links.js](../extension/shared/platform_links.js)) gegen eine strikte `https://`-Host-Allowlist (`open.spotify.com`, `www.youtube.com`, `soundcloud.com`) ohne Credentials/Custom-Ports geprüft und ausschließlich via `createElement` / `createElementNS` (lokale SVGs, `rel="noopener noreferrer"`, kein `innerHTML`, keine neuen Manifest-Permissions) gerendert ([test_matching.py](../tests/backend/test_matching.py), [test_manifest.py](../tests/extension/test_manifest.py), [test_e2e.py](../tests/extension/test_e2e.py)).

---

## Stufe 3: Finales Security-Hardening & Audit-Gate in Phase 5 (Etappe 5.1)

- [ ] **Exaktes Extension-ID-Pinning:** Optionale Konfiguration auf genau die installierte `chrome-extension://<id>` statt allgemeiner Extension-Regex.
- [ ] **Optionaler Shared-Secret-Header (`X-Chromaflow-Token`):** Schutz gegen nicht-browserbasierte lokale Clients oder geteilte Netzwerke.
- [ ] **WSL2- & Windows-Firewall-Check:** Verifizieren, dass Port `8000` (besonders bei WSL2 *Mirrored Networking*) nicht ins LAN/WLAN exponiert wird.
- [ ] **Dependency-Audit (`pip-audit`) & Produktions-Flags:** Bekannte CVEs in Python-Paketen prüfen, `CHROMAFLOW_RELOAD=false` im Alltagsbetrieb dokumentieren und optional `/docs` / `/openapi.json` deaktivierbar machen.
- [ ] **Externe Metadaten- & Plattform-Link-Prüfung (Phase 4.2):** Finale Prüfung externer Spotify-/YouTube-/SoundCloud-Plattform-Links (`https://`-Allowlist) und der Cover-Proxy-Konfiguration aus Etappe 4.1.
- [ ] **Ganzheitlicher E2E-Abschluss-Check:** Backend + Manifest V3 + Messaging + WSL2-Netzwerk gemeinsam gegen diese Checkliste prüfen.
