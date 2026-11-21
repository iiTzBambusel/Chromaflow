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

---

## Someday / Maybe

*(Ideen für spätere Phasen ohne festen Umsetzungszeitpunkt landen hier.)*

---

## Umgesetzt oder Verworfen

*(Abgeschlossene Ideen wandern hierher mit Verweis auf den umsetzenden Commit oder Etappen-Punkt.)*
