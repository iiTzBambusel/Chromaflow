# Chromaflow Popup Styleguide & Layout-Spezifikation

Dieses Dokument definiert das verbindliche Design-System, die Farb-Tokens, die Typografie und das finale Ziel-Layout des Chromaflow-Browser-Popups (**Cyberpunk / Dark Studio Telemetry**).

---

## 1. Design-Philosophie & Popup-Dimensionen

- **Stil:** Cyberpunk / Dark Studio Telemetry — hoher Kontrast, präzise `4px`-Studio-Geometrie, subtiler Neon-Glow ausschließlich auf aktiven Elementen, Live-Signalen und Hover-Zuständen.
- **Popup-Maße:** Feste Breite **`380 px`**, maximale Gesamthöhe **`580 px`** (verhindert äußere Chromium-Scrollbars; bei längeren Ergebnissen scrollt ausschließlich die innere **Matching-Tracks**-Liste).
- **Wording-Konvention:**
  - Kurze Studio-Telemetry-Labels, Badges & Action-Buttons einheitlich auf **Englisch** (`[ REC TAB AUDIO ]`, `[ STOP CAPTURE ]`, `CAPTURING`, `BUFFERING`, `SILENT`, `IDLE`, `ONLINE`, `OFFLINE`, `ERROR`).
  - Erklärende Hilfs-, Status- und Fehlermeldungen klar und verständlich auf **Deutsch**.

---

## 2. Farbpalette & CSS Custom Properties (`:root`)

```css
:root {
  /* Hintergründe */
  --bg-canvas: #090b10;
  --bg-card: #11151f;
  --bg-elevated: #171c29;

  /* Neon-Akzente */
  --neon-cyan: #00f0ff;
  --neon-magenta: #d946ef;
  --cyber-yellow: #facc15;

  /* Status-Farben */
  --status-online: #10b981;
  --status-error: #ef4444;

  /* Texte & Rahmen */
  --text-primary: #f8fafc;
  --text-muted: #94a3b8;
  --border-subtle: #1e293b;
}
```

| Token | Hex | Rolle im finalen Layout |
| :--- | :--- | :--- |
| `--bg-canvas` | `#090b10` | Nachtschwarz-Blau — Haupt-Hintergrund des gesamten Popups |
| `--bg-card` | `#11151f` | Dunkles Anthrazit — Hintergrund der Sektions-Karten (Track-Hero, Audio Capture, Matching Tracks) |
| `--bg-elevated` | `#171c29` | Helleres Anthrazit — Hover-Zustände, Listen-Einträge, innere Boxen & einklappbarer Diagnose-Drawer |
| `--neon-cyan` | `#00f0ff` | Primärfarbe — Logo/Header-Akzent, aktive Karten-Rahmen, **Key-Badge (inkl. Camelot)**, VU-Meter-Basis-Segmente |
| `--neon-magenta` | `#d946ef` | Sekundärfarbe — Haupt-Button (`[ REC TAB AUDIO ]`), **BPM-Badge & Beat-Puls**, VU-Meter-Mid-Segmente |
| `--cyber-yellow` | `#facc15` | **Genre-Badge**, `CAPTURING`/`BUFFERING`-Status-Badge, VU-Meter-Peak-Segmente & Telemetrie-Highlights |
| `--status-online` | `#10b981` | Smaragdgrün — Backend `ONLINE`-Dot, aktiver Passthrough-Indikator |
| `--status-error` | `#ef4444` | Signalrot — Backend `OFFLINE`/Fehler, `[ STOP CAPTURE ]`-Button, Fehler-Banner |
| `--text-primary` | `#f8fafc` | Fast Weiß — Songtitel, große BPM-/Key-Werte |
| `--text-muted` | `#94a3b8` | Kühles Grau — Artist, Feld-Labels, Metadaten |
| `--border-subtle` | `#1e293b` | Dunkles Schiefergrau — Standard-Rahmen (`1px solid`) und Trennlinien |

---

## 3. Typografie (100 % MV3-CSP-konform, lokal gebündelt)

Manifest V3 verbietet externe CDN-Stylesheets und Remote-Fonts. Alle Webfonts liegen daher lokal und OFL-lizenziert als `.woff2` unter `extension/fonts/`:

- **`Space Grotesk`** (`500`, `600`, `700`) → Headings, Songtitel, Artist-Namen
  - CSS-Stack: `"Space Grotesk", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`
- **`JetBrains Mono`** (`500`, `600`, `700`) → BPM, Key/Camelot, Latenz, Sample-Rate, Badges & `[ REC TAB AUDIO ]`-Buttons
  - CSS-Stack: `"JetBrains Mono", "Cascadia Mono", Consolas, ui-monospace, monospace`
  - Pflicht für alle numerischen Telemetrie-Felder: `font-variant-numeric: tabular-nums;` (kein Ziffern-Springen bei Live-Updates).

---

## 4. Geometrie, Neon-Glow & Motion

- **Ecken-Radien:** Karten & Action-Buttons **`4px`**, Badges & Status-Pills **`3px`**, Cover-Thumbnails **`4px`** (`border: 1px solid var(--border-subtle)`).
- **Glow-Disziplin:** Ruhende Karten und Rahmen bleiben flach (`1px solid var(--border-subtle)`). Subtiles Leuchten (`box-shadow: 0 0 12px rgba(..., 0.28)`) wird gezielt nur auf aktiven Elementen (aktiver `CAPTURING`-Rahmen, laufende Neon-Badges, CTA-Hover) eingesetzt.
- **Beat-Pulsieren:** Im Zustand `CAPTURING` mit erkanntem BPM pulsiert der Indikator des BPM-Badges im erkannten Tempo:
  - CSS-Variable `--beat-duration: calc(60s / var(--bpm))`
  - Muss `@media (prefers-reduced-motion: reduce)` respektieren und dann auf statisches Leuchten zurückfallen.

---

## 5. Finales Layout-Wireframe (`380 × max 580 px`)

```text
┌───────────────────────────────────────────────────────────┐
│  ||| CHROMAFLOW  v0.1.0        [ ● ONLINE · 4ms ]  [ ↻ ]  │  <- Header (44px)
├───────────────────────────────────────────────────────────┤
│  (Optional bei Klick / OFFLINE / ERROR: Diagnose-Drawer)  │  <- Einklappbar
│  ENDPOINT: localhost:8000/health · SERVICE: chromaflow... │
├───────────────────────────────────────────────────────────┤
│  ┌────────┐  Track Title (Space Grotesk 15px, ellipsis)   │  <- Track-Hero Card
│  │ Cover  │  Artist Name · Source / Live Stream           │
│  │ 64x64  │  ┌─────────┐ ┌──────────────┐ ┌────────────┐  │
│  │  Art   │  │ 128 BPM │ │ A Minor · 8A │ │ Tech House │  │  <- Neon-Badges
│  └────────┘  └─────────┘ └──────────────┘ └────────────┘  │
│  CONFIDENCE  ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░  92%                │  <- 2px Bar + Tooltip
├───────────────────────────────────────────────────────────┤
│  AUDIO CAPTURE                              [ CAPTURING ] │  <- Capture & VU Card
│  RMS  ▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮▮░░░░░░░░  -12 dB  (Cyan→Mag→Yel)│  <- Studio-VU-Meter
│  96.0 kHz · 2 Ch · PASSTHROUGH ON · TAB #1409595102       │  <- 1-Zeilen-Telemetrie
│  ┌─────────────────────────────────────────────────────┐  │
│  │                 [ REC TAB AUDIO ]                   │  │  <- Magenta / Stop: Rot
│  └─────────────────────────────────────────────────────┘  │
├───────────────────────────────────────────────────────────┤
│  MATCHING TRACKS                 7A · 8A · 9A · 8B · ±3%  │  <- Matching Card
│  ┌─────────────────────────────────────────────────────┐  │  (intern scrollbar)
│  │ [32] Track A · Artist      128 · 8A   (SP) (YT) (SC)│  │
│  │ [32] Track B · Artist      127 · 9A   (SP) (YT) (SC)│  │
│  │ [32] Track C · Artist      129 · 8B   (SP) (YT) (SC)│  │
│  └─────────────────────────────────────────────────────┘  │
└───────────────────────────────────────────────────────────┘
```

---

## 6. Komponenten-, Zustands- & Rollout-Matrix (Etappe 2.4 vs. Phase 4)

### A. Header & Einklappbarer Diagnose-Drawer
- Zeigt dauerhaft das Chroma-Welle-Brand-Icon ([logo.svg](../extension/icons/logo.svg), identisch mit den via [render_icons.py](../scripts/render_icons.py) exportierten `icon16/48/128.png`), `CHROMAFLOW`, Manifest-Version, kompakte Status-Pill (`● ONLINE · 4ms`, `● OFFLINE`, `● ERROR`) und Refresh-Button (`↻`).
- **Klick auf Status-Pill** öffnet/schließt den Diagnose-Drawer (`Endpunkt`, `Service`, `Letzter Check`). Bei `OFFLINE` oder `ERROR` klappt der Drawer **automatisch** mit deutschem Hilfetext auf (`Starte in WSL2: python3 backend/main.py`).
- **Badge-Priorität (Toolbar):** `LIVE` (während Capture läuft) überschreibt temporär das Health-Badge (`OK` / `OFF` / `ERR`).

### B. Track-Hero Card
- **Ab Etappe 4.1 (Track-Erkennung + IDEA-01):**
  - Cover-Slot zeigt dynamisch ein über den lokalen Backend-Proxy (`/api/cover/<id>`) geladenes Album-Cover (`64×64px`) mit automatischem Rückfall auf das Chroma-Welle-Studio-SVG (`#hero-cover-svg`) bei fehlendem Cover oder Ladefehler.
  - Bei erkanntem Track: Songtitel + Re-Scan-Button (`#identify-btn`), Artist (bei vorläufigem Tab-Titel-Treffer mit transparentem Hinweis `Vorläufig (Suche X/3…)` bzw. `via Tab-Titel`), aktives Genre-Badge (`--cyber-yellow`) sowie Live-BPM (mit Beat-Puls), Key/Camelot-Code und Konfidenz-Balken.
  - Solange noch kein Track erkannt wurde: `LIVE AUDIO STREAM`, im Subtitel der unveränderte Original-Tab-Titel mit CSS-Ellipsis und vollem Hover-Tooltip (während aktiver Suche `Suche läuft… (X/3) · <Tab-Titel>`, Fallback `AKTIVER TAB`; im `IDLE`: `BEREIT FÜR ANALYSE`).
- **Capture-Telemetriezeile (IDEA-01):** Bleibt ohne `TAB #<id>`-Duplikat schlank (`96.0 kHz · 2 Ch · PASSTHROUGH ON`).

### C. Capture & Live-RMS Studio-VU-Meter
- **Segmentierter LED-VU-Meter:** 20–24 vertikale Balken-Segmente mit Studio-RMS-Kalibrierung (`-54` bis `-6 dBFS`, `2 dB/Segment`: Basis `--neon-cyan` `-54..-28 dB` → Mid `--neon-magenta` ab `-26 dB` → Peak `--cyber-yellow` ab `-14 dB` Streaming-Loudness), gespeist über einen leichtgewichtigen `chrome.runtime.connect`-Port von `measureRms()` in [audio_graph.js](../extension/offscreen/audio_graph.js) — **nur solange das Popup geöffnet ist** (0 % Extra-CPU im Hintergrund).
- **Capture- & Analyse-Zustände:**

| Zustand | Badge & Farbe | VU-Meter & Telemetrie | Button |
| :--- | :--- | :--- | :--- |
| `IDLE` | `IDLE` (gedimmt) | Flacher Meter, Felder `—` | `[ REC TAB AUDIO ]` (`#d946ef`) |
| `BUFFERING` | `BUFFERING` (`#facc15`) | Live-Meter, Key bereits aktiv, BPM `SYNC…` | `[ STOP CAPTURE ]` (`#ef4444`) |
| `CAPTURING` | `CAPTURING` (`#facc15`) | Live-Meter, z. B. `96.0 kHz · 2 Ch · PASSTHROUGH ON` | `[ STOP CAPTURE ]` (`#ef4444`) |
| `SILENT` | `SILENT` (`#94a3b8`) | Meter bei 0, Hinweis *„Kein Audiosignal im Tab erkannt“* | `[ STOP CAPTURE ]` (`#ef4444`) |
| `ERROR` | `ERROR` (`#ef4444`) | Deutsche Fehlerbox unter der Telemetriezeile | `[ REC TAB AUDIO ]` (`#d946ef`) |

### D. Matching Tracks Card & Camelot-Referenz
- **Zeilen-Anatomie (ab Etappe 4.2):** Links `32×32px` farbcodierte Camelot-Studio-Kachel (`same` = Cyan, `±1` = Magenta, `parallel` = Yellow) + Titel/Artist/Genre (mit CSS-Ellipsis & Hover-Tooltip) + kompaktes `128 · 8A`-Mono-Tag; rechts lokale inline SVG-Icons (`createElementNS`) für **Spotify** (direkter Track-Link bei vorhandener Track-ID, sonst Such-Link), **YouTube** und **SoundCloud** (`target="_blank" rel="noopener noreferrer"`, strikte `https://`-Host-Allowlist).
- **Stabiler DB-Anker & Anti-Zappel-Lock:** Wird der laufende Track im Katalog gefunden (`anchor_source: "catalog_track"`), zeigen auch die Hero-Badges (`BPM`, `Key/Camelot`, ggf. `Genre`) sowie der Matching-Header die stabilen Katalog-Referenzwerte an, und die Liste bleibt für diesen Song fest gelockt.
- **Header & Abwechslung:** Zeigt kompakt die harmonisch kompatiblen Camelot-Nachbarn + `±3 %` (z. B. `7A · 8A · 9A · 8B · ±3%`) sowie einen kompakten **Shuffle-Button (`#matching-shuffle-btn`)** zum Mischen neuer Vorschläge aus dem Kandidaten-Pool. Die Liste (`#matching-list`) scrollt ausschließlich intern (`max-height: 176px`), sodass die Popup-Gesamthöhe stets `≤ 580 px` bleibt. Solange noch keine Analyse-Werte vorliegen, bleiben Camelot-Chips bzw. deutscher Hinweistext sichtbar.

| Camelot | Minor (`A` — [key_detector.py](../backend/dsp/key_detector.py)) | Major (`B` — [key_detector.py](../backend/dsp/key_detector.py)) |
| :---: | :--- | :--- |
| `1` | `G# Minor` *(Abm)* | `B Major` |
| `2` | `D# Minor` *(Ebm)* | `F# Major` *(Gb)* |
| `3` | `A# Minor` *(Bbm)* | `C# Major` *(Db)* |
| `4` | `F Minor` | `G# Major` *(Ab)* |
| `5` | `C Minor` | `D# Major` *(Eb)* |
| `6` | `G Minor` | `A# Major` *(Bb)* |
| `7` | `D Minor` | `F Major` |
| `8` | `A Minor` | `C Major` |
| `9` | `E Minor` | `G Major` |
| `10` | `B Minor` | `D Major` |
| `11` | `F# Minor` | `A Major` |
| `12` | `C# Minor` *(Dbm)* | `E Major` |

---

## 7. Security- & Zugänglichkeits-Invarianten

- **XSS-Schutz:** Sämtliche dynamischen Texte (Titel, Artist, BPM, Key, Fehlermeldungen, URLs) ausschließlich über `textContent`, `dataset.*` und `setAttribute(...)` setzen — niemals `innerHTML`, `outerHTML` oder `insertAdjacentHTML`.
- **Strikte MV3-CSP:** Keine Inline-Scripts, keine Inline-Event-Handler (`onclick`), keine externen CSS-/Font-/Bild-URLs im Grundgerüst (für externe Album-Cover ab Phase 4 strikt `https://` + sichere `<img>`-Attribute vorsehen).
- **Sichere externe Links:** Plattform-Links (Spotify, YouTube, SoundCloud) nur gegen explizite `https://`-Allowlist öffnen (`chrome.tabs.create` bzw. `rel="noopener noreferrer"`).
