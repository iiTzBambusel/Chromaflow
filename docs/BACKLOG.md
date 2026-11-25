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

---

## Someday / Maybe

*(Ideen für spätere Phasen ohne festen Umsetzungszeitpunkt landen hier.)*

---

## Umgesetzt oder Verworfen

- **IDEA-01: Lesbarer Tab-Titel statt anonymer `TAB #<id>`** *(Umgesetzt in Etappe 4.1)* — Original-Tab-Titel via `"activeTab"` im Track-Hero-Subtitel, schlanke Capture-Telemetriezeile ohne `TAB #<id>`-Duplikat und sofortiges Cleanup bei Capture-Ende ([manifest.json](../extension/manifest.json), [background.js](../extension/background.js), [popup.js](../extension/popup.js)).
