# Konzept 09: Cyberpunk Studio UI, Zweikanal-State-Management, VU-Telemetrie & Camelot-Wheel

Dieses Dokument beschreibt die theoretischen, ergonomischen und programmtechnischen Grundlagen von **Etappe 2.4**: Wie Chromaflow langsame Zustände von hochfrequenter Pegel-Telemetrie trennt, lineare RMS-Amplituden in eine studio-typische `24`-Segment-dBFS-Anzeige übersetzt, erkannte Tonarten auf das **Camelot Wheel** abbildet und die Oberfläche strikt MV3-CSP- sowie XSS-sicher gestaltet.

---

## 1. Theoretische & architektonische Grundlagen

### Zweikanal-State-Management: Persistenter Storage vs. Ephemerer Port

Im Browser-Popup treffen zwei völlig unterschiedliche Datenströme aufeinander:
1. **Langsame Zustandsänderungen (~0,5–2 Hz):** Healthcheck (`ONLINE` / `OFFLINE` / `ERROR`), Capture-Lifecycle (`IDLE` / `CAPTURING`) sowie die alle `1.5 s` eintreffenden Analyse-Snapshots (`BPM`, `Key`, `Confidence`). Diese Daten müssen erhalten bleiben, wenn der Nutzer das Popup schließt und später erneut öffnet → sie fließen über [background.js](../../extension/background.js) in **`chrome.storage.local`** und triggern im offenen Popup `chrome.storage.onChanged`.
2. **Schnelle Audio-Pegel-Telemetrie (20 Hz / alle 50 ms):** Für ein flüssig reagierendes Studio-VU-Meter darf **nicht** 20-mal pro Sekunde auf die Festplatte (`chrome.storage.local`) geschrieben werden. Zudem soll das Pegel-Messen **0 % Extra-CPU** kosten, solange das Popup geschlossen ist.

Deshalb nutzt das VU-Meter einen **ephemeren Langlebigen Port** (`chrome.runtime.connect({ name: "chromaflow:vu-meter" })`) direkt zwischen [popup.js](../../extension/popup.js) und [offscreen.js](../../extension/offscreen.js):

```mermaid
flowchart LR
    subgraph Offscreen ["Offscreen Document (offscreen.js)"]
        RMS["measureRms() (audio_graph.js)"]
        Ports["Set&lt;Port&gt; (vuPorts) + 50ms Timer"]
        Disp["AnalysisDispatcher (1.5s)"]
        RMS -->|"nur wenn vuPorts.size > 0"| Ports
    end

    subgraph SW ["Service Worker (background.js)"]
        Store["chrome.storage.local\n(Health · Capture · Analysis)"]
    end

    subgraph Popup ["Popup UI (popup.html / popup.js)"]
        VU["24-Segment Studio-VU-Meter\n&amp; Peak-Hold"]
        Hero["Header · Track-Hero · Camelot · Matching"]
    end

    Disp -->|"chrome.runtime.sendMessage"| Store
    Store -->|"init() + storage.onChanged"| Hero
    Ports <-->|"chrome.runtime.connect\n(auto-disconnect bei Popup-Close)"| VU
```

Sobald der Nutzer das Popup schließt (`pagehide` bzw. Fenster schließen), feuert in `offscreen.js` automatisch `port.onDisconnect`. Fällt das Port-`Set` auf Größe `0`, räumt `clearInterval(vuTimerId)` den Polling-Timer sofort auf.

---

### Digitale Pegel-Messung (`RMS` → `dBFS` → 24-Segment-LED-Skala)

Das menschliche Gehör empfindet Lautstärke logarithmisch, nicht linear. Ein linearer RMS-Wert $x_{\text{RMS}} \in (0, 1]$ aus [audio_graph.js](../../extension/offscreen/audio_graph.js) wird deshalb in **Dezibel Full Scale ($\text{dBFS}$)** umgerechnet:

$$L_{\text{dBFS}} = 20 \cdot \log_{10}(x_{\text{RMS}})$$

* **$0\text{ dBFS}$:** Maximale digitale Aussteuerung vor hartem Clipping ($x_{\text{RMS}} = 1.0$).
* **$-14\text{ dBFS}$:** Typische integrierte Streaming-Lautstärke (LUFS/RMS-Mittelwert auf YouTube & SoundCloud bei 100 % Player-Lautstärke).
* **$-54\text{ dBFS}$:** Unsere untere Studio-Anzeigeschwelle (`VU_MIN_DB = -54`; Werte $\le 10^{-6}$ gelten als digitale Stille `-\u221e dB`).

Da `measureRms()` die gemittelte Energie (RMS) des Browser-Tab-Signals misst und nicht nur kurze Transienten-Peaks (und der Player-Regler vor `tabCapture` zusätzlich absenkt), liegen reale Musik-Tabs meist bei ca. `-30` bis `-14 dBFS` — `0 dBFS` würde ein Sinus-Dauerton erst bei Vollausschlag erreichen. Die `24` LED-Segmente kalibrieren den Balken daher praxisnah auf **`[-54 dB, -6 dB]`** in **`2 dB`-Schritten**, während die Textanzeige rechts stets den unverfälschten physikalischen $\text{dBFS}$-Wert ausgibt:
* **Segmente `1–14` (`-54 dB` bis `-28 dB`):** Basis-Zone (`--neon-cyan`), ruhiger Hintergrund- und Vorhör-Pegel.
* **Segmente `15–20` (`-26 dB` bis `-16 dB`):** Mid-Zone (`--neon-magenta`), normaler Musik-Arbeitsbereich.
* **Segmente `21–24` (`-14 dB` bis `-6 dB`):** Peak-Zone (`--cyber-yellow`), hohe Streaming-Loudness bis kurz vor Clipping.
* **Peak-Hold:** Das höchste erreichte Segment bleibt für `12` Ticks ($\approx 600\,\text{ms}$) markiert und fällt danach kontrolliert pro Tick um `1` Segment ab.

---

### Das Camelot Wheel & Harmonic Mixing (`±3 %` BPM)

In DJ- und Studio-Workflows wird der klassische **Quintenzirkel** über das **Camelot Wheel** (`1A`–`12B`) kodiert:
* **`A` (Innerer Ring):** Moll-Tonarten (*Minor*), z. B. **`8A` = `A Minor`**.
* **`B` (Äußerer Ring):** Dur-Tonarten (*Major*), z. B. **`8B` = `C Major`** (Paralleltonart mit identischem Tonvorrat).
* **Zirkuläre Nachbarschaft (`1..12`):** Zwei benachbarte Nummern unterscheiden sich im Quintenzirkel um genau **ein Vorzeichen**. Daher harmonieren bei erkannter Tonart `N X` typischerweise vier Positionen besonders sauber:
  1. **Identisch:** `N X` (z. B. `8A`)
  2. **-1 Quinte:** `(N - 1) X` mit Umbruch `1 → 12` (z. B. `7A` = `D Minor`)
  3. **+1 Quinte:** `(N + 1) X` mit Umbruch `12 → 1` (z. B. `9A` = `E Minor`)
  4. **Paralleltonart (Relative Major/Minor):** `N (A↔B)` (z. B. `8B` = `C Major`)

Ergänzend begrenzt der **`±3 %`-BPM-Korridor** Tempo-Sprünge beim Pitch-Adjust auf unhörbare Tonhöhenverschiebungen (z. B. bei `128 BPM`: `124–132 BPM`).

---

### MV3-CSP, lokale Webfonts, XSS-Schutz & Accessibility

* **Lokale `.woff2`-Schriften unter `extension/fonts/`:** Da Manifest V3 `style-src 'self'` und `font-src 'self'` erzwingt, sind `Space Grotesk` und `JetBrains Mono` als variable WOFF2-Dateien inklusive `OFL.txt` lokal gebündelt. `font-variant-numeric: tabular-nums` verhindert das Zittern von Spalten bei sekündlichen BPM-/Latenz-/dB-Updates.
* **Striktes `textContent`-DOM-Modell:** Kein einziger dynamischer Wert (Tonart-Strings, Fehlermeldungen, Camelot-Chips) berührt jemals `innerHTML`.
* **Bewegungsreduktion (`prefers-reduced-motion`):** Der BPM-Beat-Puls berechnet die Periodendauer deklarativ per CSS Custom Property `--beat-duration: calc(60s / var(--bpm))`, fällt unter `@media (prefers-reduced-motion: reduce)` aber auf ein ruhiges statisches Leuchten zurück.

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

* **Enharmonische Normalisierung & Ring-Arithmetik in [camelot.js](../../extension/shared/camelot.js):**
  * `normalizeKeyName()` bereinigt per RegExp `^([A-Ga-g])([#b]?)\s+(Major|Minor|Maj|Min)$` Schreibweisen und mappt Flat-Aliase (`Ab`→`G#`, `Bb`→`A#`, `Eb`→`D#`, `Db`→`C#`, `Gb`→`F#`, `Cb`→`B`) über `ENHARMONIC_TONIC_MAP` auf exakt jene 24 kanonischen Kreuz-Tonarten aus [key_detector.py](../../backend/dsp/key_detector.py).
  * `wrapCamelotNumber(num)` berechnet `((num - 1 + 12) % 12) + 1`, sodass `1 - 1` ohne negative Modulo-Falle in JavaScript sauber auf `12` und `12 + 1` auf `1` rollt.
  * `formatKeyWithCamelot(rawKey)` reicht unbekannte nicht-leere Strings unverändert weiter — im Verbund mit `textContent` bleiben damit sogar HTML-Strings in Tests sichtbar, werden aber niemals geparst.
* **Zustandsbehaftetes Peak-Hold-Closure in [vu_meter.js](../../extension/shared/vu_meter.js):**
  * `createPeakHoldState()` kapselt `heldIndex` und `remainingHold` privat im Closure und exportiert `{ update, reset, get peakIndex }` mit nativem ES-Getter, sodass kein Aufrufer inkonsistente Haltezähler von außen überschreiben kann.
  * `getSegmentZone()` und `dbToLitSegments()` sind komplett DOM-freie reine Funktionen (*Pure Functions*), die identisch von `offscreen.js` (Umrechnung in `dBFS`), `popup.js` (LED-Rendering) und Playwright-Tests importiert werden.
* **Port-Multiplexing & Ressourcen-Cleanup in [offscreen.js](../../extension/offscreen.js):**
  * `vuPorts = new Set()` verwaltet beliebig viele verbundene Extension-Views; ein einziger `setInterval(..., 50)`-Timer bedient alle Ports über `Array.from(vuPorts)` (Schutz gegen Iteration während `Set.delete` bei Port-Fehler).
  * Der Security-Guard `if (port.sender?.id !== chrome.runtime.id) return;` blockt Port-Verbindungen außerhalb der eigenen Extension-ID ab; sowohl `stopActiveCapture()` als auch `handleUnexpectedStreamEnded()` rufen `disconnectAllVuPorts()` auf.
* **Studio-Zustandsauflösung, Drawer-Steuerung & XSS-sichere Chip-DOM-Erzeugung in [popup.js](../../extension/popup.js):**
  * `resolveStudioState(captureSnap, analysisSnap)` führt `captureState` (Hardware-/Stream-Sicht) und `analysisState` (DSP-/Netzwerk-Sicht) deterministisch auf die sieben UI-Zustände (`idle`, `starting`, `buffering`, `capturing`, `silent`, `reconnecting`, `error`) zusammen.
  * `drawerUserPinned` speichert manuelle Klicks auf die Status-Pill; wechselt `resolvedState !== lastHealthState` (z. B. Erholung von `OFFLINE`/`ERROR` auf `ONLINE`), wird der Pin automatisch zurückgesetzt, damit der Diagnose-Drawer wieder zuklappt.
  * `#confidence-tooltip` nutzt einen reinen CSS-Hover/Focus-Tooltip (`role="tooltip"` statt nativem HTML-`title`), weil Chromium native `title`-Tooltips während offener Hover-Anzeige nicht dynamisch aktualisiert.
  * `buildVuMeterSegments()` und `renderMatchingCard()` nutzen `document.createDocumentFragment()`, `document.createElement("span")`, `dataset.*` und `replaceChildren()` — minimaler DOM-Reflow ohne String-HTML.
  * Im `port.onDisconnect`-Handler räumt `void chrome.runtime.lastError;` mögliche MV3-Meldungen lautlos ab, falls das Offscreen-Dokument gerade geschlossen wurde; `window.addEventListener("pagehide", disconnectVuPort)` trennt den Port explizit beim Schließen des Popups.
