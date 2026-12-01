# Security Policy

## Unterstützte Versionen

| Version | Status |
| :--- | :--- |
| `1.0.x` *(inkl. `1.0.0-rc.1`)* | ✅ Unterstützt |
| `< 1.0` | ❌ Nicht mehr unterstützt |

## Sicherheitslücken melden

Bitte melde vermutete Sicherheitslücken **nicht** über ein öffentliches GitHub Issue.

Nutze stattdessen **GitHub Private Vulnerability Reporting** direkt im Repository unter:
**Security → Advisories → Report a vulnerability**

Hilfreiche Angaben für eine schnelle Einordnung:
- Betroffene Komponente (Python-Backend oder Chromium-Extension)
- Schritte zur Reproduktion (idealerweise mit minimalem Beispiel)
- Erwartetes vs. tatsächliches Verhalten

## Sicherheitsmodell im Überblick

- **Lokal betriebenes Backend:** Das FastAPI-Backend läuft lokal (`localhost:8000`) mit strikter CORS-/Origin-Validierung (`HTTP 403`), gestreamtem Upload-Limit (`10 MiB`), Concurrency-Begrenzung und SSRF-gehärtetem Cover-Proxy.
- **Least-Privilege-Extension (Manifest V3):** Minimale Berechtigungen (`tabCapture`, `offscreen`, `storage`, `activeTab`; `host_permissions` strikt auf `http://localhost:8000/*`), lokal gebündelte OFL-Fonts ohne externe CDNs und XSS-sicheres DOM-Rendering ohne `innerHTML`.
- **Datensparsamkeit:** Kein Nutzer-Tracking und keine persistente Speicherung abgegriffener Audio-Streams.

Eine ausführliche technische Übersicht der umgesetzten Schutzmaßnahmen findest du unter [docs/SECURITY.md](docs/SECURITY.md).
