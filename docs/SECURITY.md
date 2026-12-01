# Chromaflow Sicherheitsarchitektur & Hardening-Übersicht

Dieses Dokument bündelt die umgesetzten Sicherheitsmaßnahmen für das lokale FastAPI-Backend, die Chromium-Extension (Manifest V3) sowie die WSL2-Netzwerkbrücke. Hinweise zum Melden von Sicherheitslücken finden sich in der [Security Policy](../SECURITY.md).

---

## Bedrohungsmodell (Kurzüberblick)

- **Gehärtete Ausführungs- und Datengrenzen:** Die Audio-Pipeline nutzt keine Shell-Aufrufe, kein `eval`/`exec` und kein `pickle`, liest lokale Katalogdaten ausschließlich über parametrisierte Read-Only-SQL-Queries (`?mode=ro`) und schreibt zur Laufzeit keine Dateien auf Disk.
- **Primäre Risiken bei lokal laufenden Dev-/Audio-Backends:**
  1. **Cross-Origin-Zugriff auf `localhost:8000` (CSRF / Drive-by):** Fremde Webseiten in anderen Browser-Tabs könnten ohne strikte CORS- & Origin-Prüfung lokale Analyse- oder Session-Requests auslösen.
  2. **Memory-/CPU-DoS:** Unbegrenzte Uploads, manipulierte WAV-Header oder ungebremste Parallelanfragen könnten Arbeitsspeicher und CPU erschöpfen.
  3. **Netzwerk-Exposition (`0.0.0.0:8000`):** Im WSL2-Mirrored-Networking-Mode oder bei offenen Firewall-Regeln könnte Port `8000` ins lokale Netzwerk ragen.
  4. **Extension-Risiken:** Übermäßige `host_permissions` oder unsicheres DOM-Rendering im Popup (`innerHTML`).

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

## Stufe 3: v1.0 Produktions-Hardening & Audit-Gate (Etappe 5.1 – abgeschlossen)

- [x] **Fail-Closed Extension-ID-Pinning (`CHROMAFLOW_ALLOWED_EXTENSION_IDS`):** Optionale kommagetrennte Liste aus 32-Zeichen-Extension-IDs (`^[a-p]{32}$`) in [main.py](../backend/main.py); ungültige Einträge schlagen beim Start mit `ValueError` fehl (*Fail-Closed*), gepinnte IDs schließen alle anderen `chrome-extension://`-Origins per `403` und CORS aus ([test_security.py](../tests/backend/test_security.py)).
- [x] **Deaktivierbare API-Docs im Produktionsmodus (`CHROMAFLOW_ENABLE_DOCS`):** Bei `CHROMAFLOW_RELOAD=false` (oder explizit `CHROMAFLOW_ENABLE_DOCS=false`) werden `/docs`, `/redoc` und `/openapi.json` mit `HTTP 404` abgeschaltet ([main.py](../backend/main.py)).
- [x] **Erweiterte HTTP-Security-Header & Least-Privilege CORS:** Zusätzliche Header `Referrer-Policy: no-referrer` und `X-Frame-Options: DENY` auf allen Antworten sowie verschlankte `allow_headers=["Content-Type"]` ([main.py](../backend/main.py)).
- [x] **Automatisierter Dependency-Audit (`pip-audit`) & Least-Privilege CI/CD:** `pip-audit` lokal in [requirements-dev.txt](../requirements-dev.txt) / [doctor.py](../scripts/doctor.py) sowie als fester CI-/Release-Job in [ci.yml](../.github/workflows/ci.yml) und [release.yml](../.github/workflows/release.yml) (`permissions: contents: read` bzw. `write` erst im Publish-Step).
- [x] **Ganzheitliches OWASP-/CWE-Audit (Etappe 5.1):** Geprüfte Absicherung gegen Path Traversal / LFI (`cover_id`, `session_id`, Read-Only-SQLite), SSRF (`cover_proxy.py`), SQLi, XSS/CSP, CSRF/Clickjacking und DoS/ReDoS.

---

## WSL2 (*Mirrored Networking*) & Windows-Firewall-Checkliste (Port `8000`)

Da das Backend in WSL2 an `0.0.0.0:8000` bindet (damit Windows-Brave `http://localhost:8000` erreicht), sollte bei aktivem **WSL2 Mirrored Networking** oder gemeinsamen Netzwerken sichergestellt sein, dass Port `8000` nicht unnötig ins lokale LAN exponiert wird:

1. **In WSL2 prüfen, ob Port `8000` nur bei laufendem Backend offen ist:**
   ```bash
   ss -tlnp | grep :8000
   ```
2. **In Windows PowerShell aktive Verbindungen & Firewall-Regeln für Port `8000` prüfen:**
   ```powershell
   Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | Format-Table LocalAddress,LocalPort,State,OwningProcess
   Get-NetFirewallPortFilter | Where-Object { $_.LocalPort -eq 8000 } | Get-NetFirewallRule | Format-Table DisplayName,Direction,Action,Profile,Enabled
   ```
3. **Empfehlung:** Eingehenden LAN-Traffic auf TCP-Port `8000` im `Public`- und `Private`-Profil der Windows Defender Firewall blockieren (Browser → `localhost:8000` auf demselben Rechner bleibt davon unberührt).

---

## Geplante Hardening-Erweiterungen (Post-v1.0 / Remote-Betrieb in `IDEA-03`)

- **Shared-Secret-Header (`X-Chromaflow-Token` via `CHROMAFLOW_API_KEY`):** Authentifizierung für selbst gehostete Docker-Backends über HTTPS / Cloudflare Tunnel inklusive Extension-Options-UI ([BACKLOG.md](BACKLOG.md)).
- **Container-Hardening:** Non-Root-User, `CHROMAFLOW_RELOAD=false`, `HEALTHCHECK` und konfigurierbare Mehrbenutzer-Limits im Docker-Setup (`IDEA-03`).
