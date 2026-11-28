# Chromaflow Ideen-Backlog & Someday / Maybe

Ausgearbeitete Produkt-, UX- und Technik-Ideen abseits der verbindlichen Phasen-Checkliste in [PROJECT_PLAN.md](PROJECT_PLAN.md). Ideen entstehen interaktiv über den Workspace-Skill [backlog/SKILL.md](../.agents/skills/backlog/SKILL.md).

---

## Aktive Ideen (Ausgearbeitet)

### IDEA-02: Logo-Redesign & Einheitliches Cyberpunk-Branding
- **Status:** `Ausgearbeitet`
- **Priorität:** `Mittel`
- **Bezug:** `Phase 5 / Etappe 5.1` *(oder flexibel zwischendurch vor Release)*
- **Problem & Zielbild:** Die aktuellen PNG-Icons (`extension/icons/icon16.png`, `icon48.png`, `icon128.png`) nutzen noch die veralteten Blau/Indigo/Grün-Platzhalterfarben aus Etappe 2.1 und passen optisch nicht zum Cyberpunk-/Dark-Studio-Design aus [STYLEGUIDE.md](STYLEGUIDE.md). Ziel ist ein einheitliches, auch in `16×16 px` gestochen scharfes Chromaflow-Logo.
- **Abgestimmter Ansatz:**
  - **Motiv-Exploration:** `3–4` bewusst unterschiedliche Richtungen (*Chroma-Welle / Spektrum-Prisma*, *Camelot-Wheel / Vinyl-Ring + Beat-Puls*, *Minimalistisches Geometrie-Monogramm `CF`*) über den eingebauten `image-generator` erstellen und nebeneinander im klickbaren Carousel-Artifact vergleichen.
  - **Farb- & Stil-Linie:** Strikt nach [STYLEGUIDE.md](STYLEGUIDE.md) (`#090b10`, Cyan `#00f0ff`, Magenta `#d946ef`, Yellow `#facc15`) mit klarem Kontrast für `16×16 px`.
  - **Scope:** Komplettes Branding — Toolbar-/Manifest-Icons (`icon16.png`, `icon48.png`, `icon128.png`), Popup-Header-SVG (`.brand-icon`), Track-Hero-Fallback-SVG (`.cover-slot`) und optional Header-Logo in [README.md](../README.md).
  - **Asset-Pipeline:** Gewählten Favoriten als sauberes Master-SVG (`extension/icons/logo.svg`) umsetzen und per kleinem, reproduzierbarem Playwright-/Chromium-Skript exakt als `16/48/128`-PNGs exportieren (keine neuen Pakete oder Plugins nötig).
- **Architektur- & Security-Hinweise:** 100 % MV3-CSP-konform (nur lokale Assets, keine neuen Manifest-Permissions); PNG-Header (`IHDR`) und exakte Abmessungen bleiben automatisch über [test_manifest.py](../tests/extension/test_manifest.py) abgesichert.

### IDEA-03: Self-Hosted Docker-Backend, Cloudflare Tunnel & API-Key-Schutz
- **Status:** `Ausgearbeitet`
- **Priorität:** `Mittel`
- **Bezug:** `Phase 5 / Etappe 5.2 (Deployment & Remote-Betrieb)` *(nach Abschluss von Etappe 5.1)*
- **Problem & Zielbild:** Das Backend soll später als Docker-Container auf einem selbst gehosteten Server (z. B. Homeserver oder VPS) laufen, sodass mehrere Nutzer ohne eigenes lokales Python-/WSL2-Setup per Chromaflow-Extension darauf zugreifen können — zu `0 €` Zusatzkosten (kostenlose HTTPS-Subdomain z. B. über DigitalPlat + Cloudflare Free DNS & Cloudflare Tunnel), ohne offene Ports im Heimrouter und geschützt gegen unbefugte Fremdanfragen.
- **Abgestimmter Ansatz:**
  - **Server & Docker:** Produktionsreifes `Dockerfile` (Non-Root-User, `CHROMAFLOW_RELOAD=false`, `HEALTHCHECK`, optional deaktivierbares `/docs`/`/openapi.json`) und `docker-compose.yml` inkl. optionalem `cloudflared`-Sidecar-Profil (`CLOUDFLARE_TUNNEL_TOKEN` via `.env`, 0 offene Router-Ports), konfigurierbaren Mehrbenutzer-Limits (`CHROMAFLOW_MAX_CONCURRENT_ANALYSES`, `CHROMAFLOW_MAX_SESSIONS`, CPU-/RAM-Caps) sowie Schritt-für-Schritt-Setup-Doku für kostenlose HTTPS-Subdomain + Cloudflare Tunnel.
  - **API-Key-Schutz (`X-Chromaflow-Token`):** Gemeinsamer starker Shared-API-Key via `CHROMAFLOW_API_KEY` (im lokalen Dev-Modus ohne Env-Var weiterhin optional/aus). Wenn gesetzt, verlangen alle `/api/*`-Endpunkte (`/api/analyze`, `/api/identify`, `/api/cover/{cover_id}`, `/api/sessions/{session_id}`) den Header `X-Chromaflow-Token` (geprüft per `secrets.compare_digest()`, sonst `HTTP 401`); `GET /health` bleibt für den lokalen Docker-`HEALTHCHECK` ohne sensible Details frei (bzw. optional mit Auth-Prüfendpunkt).
  - **Extension-UX (Zahnrad-Button & Options-Seite):** Kompakter Zahnrad-Button (`⚙`) im Popup-Header direkt neben dem Health-Reload (`↻`), der per `chrome.runtime.openOptionsPage()` eine eigene Options-Seite (`extension/options.html` / `options.js` im Dark-Studio-Design aus [STYLEGUIDE.md](STYLEGUIDE.md)) öffnet — mit umschaltbaren Verbindungsprofilen (*Lokal (WSL2)* vs. *Homeserver (Remote)*), Passwortfeld für `X-Chromaflow-Token`, *„Verbindung & Key testen“* und *„Auf Lokal zurücksetzen“*.
- **Architektur- & Security-Hinweise:**
  - **Least-Privilege (`optional_host_permissions`):** Standard-`host_permissions` in [manifest.json](../extension/manifest.json) bleiben auf `http://localhost:8000/*`; externe Remote-Hosts erzwingen strikt `https://` und werden erst beim Speichern gezielt über `optional_host_permissions: ["https://*/*"]` + `chrome.permissions.request({ origins: ["https://<host>/*"] })` freigeschaltet.
  - **Key-Hygiene & authentifizierte Cover:** Der API-Key liegt ausschließlich in `chrome.storage.local` (niemals in `chrome.storage.sync` oder URL-Query-Parametern). Da `<img>`-Tags keine Custom-Header senden können, lädt [popup.js](../extension/popup.js) geschützte Cover-Thumbnails per `fetch(..., { headers: { "X-Chromaflow-Token": ... } })` → `Blob` → `URL.createObjectURL(...)` inkl. sauberem `URL.revokeObjectURL(...)`-Cleanup.
  - **Dynamische Backend-URL:** Alle Extension-Kontexte ([background.js](../extension/background.js), [offscreen.js](../extension/offscreen.js), [analysis_dispatcher.js](../extension/offscreen/analysis_dispatcher.js), [track_recognizer.js](../extension/offscreen/track_recognizer.js), [popup.js](../extension/popup.js)) beziehen URL & Key zentral mit Fallback auf `http://localhost:8000` (inkl. dynamischer `validateCoverProxyUrl`-Prüfung und [SECURITY.md](SECURITY.md)-Anbindung).

### IDEA-05: Song-Verlauf (History), Offline-Match-Cache & Vollbild-Tab
- **Status:** `Ausgearbeitet`
- **Priorität:** `Mittel`
- **Bezug:** `Nach Phase 5 / Etappe 5.1 (Post-v1.0-Ausbau)`
- **Problem & Zielbild:** Aktuell verschwinden erkannte Songs samt ihren Matching-Tracks aus dem Popup, sobald der nächste Track im Tab beginnt oder `[ STOP CAPTURE ]` geklickt wird. Ziel ist eine kompakte **Song-Verlaufsansicht** direkt im Popup (mit den **10 zuletzt erkannten Songs** inklusive jeweils bis zu **10 gespeicherten Matching-Tracks**) sowie die Option, denselben Verlauf im **Vollbild-Browser-Tab (`extension/history.html`)** zu öffnen.
- **Abgestimmter Ansatz:**
  - **Genereller Tab-Switch im Popup (`[ LIVE ]` | `[ VERLAUF ]`):** Eine schmale Studio-Tab-Leiste unter dem Header tauscht die komplette Live-Ansicht gegen den Verlauf (und zurück); laufendes Tab-Capture läuft im Hintergrund unterbrechungsfrei weiter. Im Verlaufs-Header sitzen `↗ Im Tab öffnen` und `Verlauf leeren`.
  - **Klickbare Liste & Detail-Ansicht im Popup:** Zeigt bis zu `10` deduplizierte Verlauf-Songs (Camelot-Kachel, Titel, Artist, `BPM · Camelot`, Zeitstempel, Einzel-Löschen). Ein Klick öffnet die Detail-Ansicht: oben fixiert der ausgewählte Song als kompakte Hero-Karte (Titel, Artist, feste BPM, Key/Camelot, Genre, eigene Plattform-Links + `← Zurück`), darunter scrollbar seine bis zu `10` Matching-Tracks (inkl. Plattform-Icons & optionalem **Shuffle-Button (`↻`)** bei erreichbarem Backend).
  - **Vollbild-Tab (`extension/history.html`):** Öffnet per `chrome.tabs.create(...)` eine eigene Dark-Studio-Seite ([STYLEGUIDE.md](STYLEGUIDE.md)) im Split-Layout (links 10 Songs, rechts ausgewählter Song + Matches), ohne dass das Popup beim Öffnen externer Links automatisch schließt.
  - **Offline-fähiger Ringpuffer (`chrome.storage.local`):** Speichert maximal `10` Songs × bis zu `10` gecachte Matches (~30–80 KB JSON) inklusive eigener Plattform-Links, sodass Verlauf und Empfehlungen auch bei gestopptem Backend komplett lesbar und anklickbar bleiben.
- **Architektur- & Security-Hinweise:**
  - **Least-Privilege (`0` neue Permissions):** `storage` ist bereits in [manifest.json](../extension/manifest.json) vorhanden; `chrome.tabs.create` für eigene Extension-Seiten benötigt kein `"tabs"`.
  - **XSS- & CSP-Schutz:** Popup-Verlauf und `history.html` rendern ausschließlich via `textContent`, `createElement` und `createElementNS` (kein `innerHTML`, nur lokale WOFF2-Fonts) und prüfen beim Lesen **alle** gecachten Plattform-URLs erneut gegen `validatePlatformUrl()` in [platform_links.js](../extension/shared/platform_links.js).
  - **Kein Base64-Cover-Bloat:** Statt kurzlebiger `/api/cover/{id}`-URLs oder Base64-Blobs nutzt der Verlauf lokale Camelot-Kacheln bzw. das Studio-SVG.

---

## Someday / Maybe

### IDEA-04: Cross-Platform Desktop-Tray-App (Windows & Linux)
- **Status:** `Someday / Maybe`
- **Priorität:** `Niedrig`
- **Bezug:** `Unabhängig nach v1.0-Release` *(baut auf `IDEA-03` Remote-Backend & API-Key auf)*
- **Problem & Zielbild:** Chromaflow soll perspektivisch auch außerhalb des Browsers funktionieren (z. B. für Spotify Desktop, VLC, Spiele oder DJ-Software) über eine leichtgewichtige Desktop-App, die inaktiv im System-Tray (Taskleiste) wartet und erst bei Klick auf Capture Audio abgreift — gegen exakt dasselbe FastAPI-Backend.
- **Abgestimmter Ansatz:**
  - **Plattform & Stack:** Cross-Platform für **Windows & Linux** bevorzugt mit **Tauri (Rust + Webview)** — native Tray-Integration, kleines Binary und weitgehende Wiederverwendung des bestehenden Studio-UIs ([STYLEGUIDE.md](STYLEGUIDE.md), Camelot- & VU-Meter-Logik, lokale Fonts).
  - **System-Audio-Abgriff:** Dynamisch bis `96 kHz` per **WASAPI Loopback** (Windows, perspektivisch App-/Prozess-isoliert) bzw. **PipeWire/PulseAudio-Monitor** (Linux), inkl. Resampling auf `22.05 kHz` + WAV-Streaming an das bestehende Backend.
  - **Metadaten-Fallback:** Optionaler Titel-Abgriff via **Windows SMTC** bzw. **Linux MPRIS (D-Bus)** als Äquivalent zum Browser-`tab_title`.
  - **Repo-Strategie:** Bewusst noch offen — wird erst beim Projektstart entschieden (entweder isolierter Ordner `desktop/` im Monorepo für synchronen API-Vertrag oder separates Repo `chromaflow-desktop` für getrennte Windows-/Linux-Releases).
- **Architektur- & Security-Hinweise:**
  - 100 % kompatibel zum bestehenden Backend-Vertrag (`/api/analyze`, `/api/identify`, `/api/cover/{id}`, `DELETE /api/sessions/{id}`, `GET /health`).
  - Native Desktop-Clients senden keinen Browser-`Origin`-Header — im Remote-Betrieb schützt daher derselbe `X-Chromaflow-Token`-API-Key über HTTPS aus **`IDEA-03`** (Key lokal sicher gespeichert, niemals in der URL; siehe [SECURITY.md](SECURITY.md)).

---

## Umgesetzt oder Verworfen

- **IDEA-01: Lesbarer Tab-Titel statt anonymer `TAB #<id>`** *(Umgesetzt in Etappe 4.1)* — Original-Tab-Titel via `"activeTab"` im Track-Hero-Subtitel, schlanke Capture-Telemetriezeile ohne `TAB #<id>`-Duplikat und sofortiges Cleanup bei Capture-Ende ([manifest.json](../extension/manifest.json), [background.js](../extension/background.js), [popup.js](../extension/popup.js)).
