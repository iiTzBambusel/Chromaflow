# Chromaflow Ideen-Backlog & Someday / Maybe

Ausgearbeitete Produkt-, UX- und Technik-Ideen abseits der verbindlichen Phasen-Checkliste in [PROJECT_PLAN.md](docs/PROJECT_PLAN.md). Ideen entstehen interaktiv über den Workspace-Skill [backlog/SKILL.md](.agents/skills/backlog/SKILL.md).

---

## Aktive Ideen (Ausgearbeitet)

### IDEA-01: Lesbarer Tab-Titel statt anonymer `TAB #<id>`
- **Status:** `Ausgearbeitet`
- **Priorität:** `Mittel`
- **Bezug:** `Phase 4 / Etappe 4.1`
- **Problem & Zielbild:** Eine numerische Browser-ID (`TAB #1409595102`) liefert im Alltag keinen erkennbaren Kontext zum abgegriffenen Tab.
- **Abgestimmter Ansatz:**
  - **Anzeigeort:** Track-Hero-Subtitel zeigt den Original-Tab-Titel über die volle Breite mit CSS-Ellipsis (inkl. vollem Titel als Hover-Tooltip); die Capture-Telemetriezeile bleibt ohne Tab-Duplikat schlank (`96.0 kHz · 2 Ch · PASSTHROUGH ON`).
  - **Titel-Format:** Unveränderter Original-Tab-Titel (nur per Ellipsis gekürzt, keine Plattform-Suffix-Bereinigung); Fallback `AKTIVER TAB`, falls kein Titel lesbar ist.
  - **Aktualisierung:** Einmalig beim Capture-Start auslesen und temporär in `captureState` halten; beim erneuten Öffnen des Popups auf demselben Tab (`tab.id === captureState.tabId`) frisch über `"activeTab"` aktualisieren; bei `[ STOP CAPTURE ]` bzw. Tab-Ende sofort löschen.
- **Architektur- & Security-Hinweise:** Ergänzt gezielt `"activeTab"` (strikt kein `"tabs"`) in [manifest.json](extension/manifest.json); XSS-sicheres Rendering ausschließlich via `textContent`; Least-Privilege-Dokumentation in [SECURITY.md](docs/SECURITY.md) sowie Permission-/E2E-Tests in [test_manifest.py](tests/extension/test_manifest.py) und [test_e2e.py](tests/extension/test_e2e.py) entsprechend erweitern.

### IDEA-02: Logo-Redesign & Einheitliches Cyberpunk-Branding
- **Status:** `Ausgearbeitet`
- **Priorität:** `Mittel`
- **Bezug:** `Phase 5 / Etappe 5.1` *(oder flexibel zwischendurch vor Release)*
- **Problem & Zielbild:** Die aktuellen PNG-Icons (`extension/icons/icon16.png`, `icon48.png`, `icon128.png`) nutzen noch die veralteten Blau/Indigo/Grün-Platzhalterfarben aus Etappe 2.1 und passen optisch nicht zum Cyberpunk-/Dark-Studio-Design aus [STYLEGUIDE.md](docs/STYLEGUIDE.md). Ziel ist ein einheitliches, auch in `16×16 px` gestochen scharfes Chromaflow-Logo.
- **Abgestimmter Ansatz:**
  - **Motiv-Exploration:** `3–4` bewusst unterschiedliche Richtungen (*Chroma-Welle / Spektrum-Prisma*, *Camelot-Wheel / Vinyl-Ring + Beat-Puls*, *Minimalistisches Geometrie-Monogramm `CF`*) über den eingebauten `image-generator` erstellen und nebeneinander im klickbaren Carousel-Artifact vergleichen.
  - **Farb- & Stil-Linie:** Strikt nach [STYLEGUIDE.md](docs/STYLEGUIDE.md) (`#090b10`, Cyan `#00f0ff`, Magenta `#d946ef`, Yellow `#facc15`) mit klarem Kontrast für `16×16 px`.
  - **Scope:** Komplettes Branding — Toolbar-/Manifest-Icons (`icon16.png`, `icon48.png`, `icon128.png`), Popup-Header-SVG (`.brand-icon`), Track-Hero-Fallback-SVG (`.cover-slot`) und optional Header-Logo in [README.md](README.md).
  - **Asset-Pipeline:** Gewählten Favoriten als sauberes Master-SVG (`extension/icons/logo.svg`) umsetzen und per kleinem, reproduzierbarem Playwright-/Chromium-Skript exakt als `16/48/128`-PNGs exportieren (keine neuen Pakete oder Plugins nötig).
- **Architektur- & Security-Hinweise:** 100 % MV3-CSP-konform (nur lokale Assets, keine neuen Manifest-Permissions); PNG-Header (`IHDR`) und exakte Abmessungen bleiben automatisch über [test_manifest.py](tests/extension/test_manifest.py) abgesichert.

---

## Someday / Maybe

*(Ideen für spätere Phasen ohne festen Umsetzungszeitpunkt landen hier.)*

---

## Umgesetzt oder Verworfen

*(Abgeschlossene Ideen wandern hierher mit Verweis auf den umsetzenden Commit oder Etappen-Punkt.)*
