# Konzept 11: Akustisches Fingerprinting, Upgrade-State-Machine & SSRF-freier Cover-Proxy

Dieses Dokument erklärt die theoretischen Grundlagen und die programmtechnische Umsetzung der **Track-Erkennung & Metadaten-Anreicherung** in Chromaflow (Etappe 4.1 inklusive Backlog-Idee **IDEA-01**).

---

## 1. Theoretische & mathematische Grundlagen

### 1.1 Akustisches Fingerprinting (Constellation Maps)
Im Gegensatz zu reinen Text-Suchen arbeitet Audio-Fingerprinting (hier über `shazamio` / `shazamio-core` in Rust) **direkt auf der Wellenform**:

1. **Spektrogramm:** Das Audiosignal wird über eine Short-Time Fourier Transform (STFT) in ein Zeit-Frequenz-Spektrogramm zerlegt.
2. **Peak-Extraktion (*Constellation Map*):** Nur die energiereichsten lokalen Maxima $(t_i, f_i)$ im Spektrogramm bleiben erhalten. Dadurch ist die Darstellung extrem robust gegen Hintergrundgeräusche, leichte Kompression oder Voiceover (z. B. Hintergrundmusik in einem YouTube-Video).
3. **Kombinatorische Hash-Paare:** Jeweils ein Ankerpunkt $(t_1, f_1)$ wird mit benachbarten Zielpunkten $(t_2, f_2)$ in einer Zielzone zu kompakten Hashes $(f_1, f_2, t_2 - t_1)$ kombiniert. Nur diese kompakte Signatur wird an den Erkennungsdienst gesendet — **kein** Roh-Audio-Upload.

### 1.2 Hybrid-Kaskade & 3-Versuche-Upgrade-State-Machine
Ruhige Intros, Ambient-Breakdowns oder Sprechpassagen liefern beim ersten Scan oft noch keine eindeutige Constellation Map. Eine starre Einmal-Abfrage würde dort „steckenbleiben“. Chromaflow kombiniert daher zwei Stufen mit einer zustandsbehafteten Upgrade-State-Machine:

```mermaid
stateDiagram-v2
    [*] --> Buffering: "< 4.5s Audio oder Stille"
    Buffering --> Scanning: "Ringpuffer >= 4.5s"

    Scanning --> FingerprintLocked: "Shazam Treffer\n(source='fingerprint', 45s Lock)"
    Scanning --> ProvisionalTabTitle: "Shazam Miss + valider iTunes-Treffer\n(source='tab_title', is_provisional=true)"
    Scanning --> UnmatchedRetry: "Shazam Miss + kein/unsicherer Titel\n(scan_attempts < 3)"

    ProvisionalTabTitle --> Scanning: "Cooldown 18s\n(solange scan_attempts < 3)"
    UnmatchedRetry --> Scanning: "Cooldown 12s\n(solange scan_attempts < 3)"

    ProvisionalTabTitle --> TabTitleFinal: "3. Versuch ohne Upgrade\n(can_upgrade=false)"
    UnmatchedRetry --> UnmatchedFinal: "3. Versuch ohne Treffer\n(can_upgrade=false)"

    FingerprintLocked --> Scanning: "Regime-Switch (10s Debounce) /\nTitel-Wechsel / 45s Check / Force"
    TabTitleFinal --> Scanning: "Regime-Switch / Titel-Wechsel / Force"
    UnmatchedFinal --> Scanning: "Regime-Switch / Titel-Wechsel / Force"
```

- **False-Positive-Schutz bei Stille, Skew & Nicht-Musik-Titeln:** `TrackRecognitionService` überspringt Fingerprinting unterhalb von `MIN_IDENTIFY_RMS = 0.004` (~`-48 dBFS`), sodass leises Grundrauschen keinen Fehl-Treffer auslöst. `ShazamProvider` setzt zudem `max_skew = 0.04` (±4 % Zeit-/Frequenz-Toleranz für DJ-Pitch), während `ItunesCatalogProvider` einen strengen normalisierten Token-Overlap (`>= 0.5` pro Artist/Title bzw. `>= 0.70` und mindestens `2` bedeutungstragende Tokens ohne Split) verlangt. So führt ein Vlog-Titel wie *„Mein Wochenend-Vlog #12“* niemals zu einem falschen Song-Treffer, sondern lässt `shazamio` ehrlich die Hintergrundmusik suchen.
- **Transparenz im UI:** Während des initialen Pufferns zeigt das Popup `Track-Suche startet…`; solange `can_upgrade = true`, erscheint `Vorläufig (Suche 1/3…)` bzw. `Suche läuft… (1/3)`. Nach dem 3. automatischen Versuch ohne Shazam-Upgrade endet die aktive Suche ruhig (`can_upgrade = false`), bis ein Regime-Switch (`regime_epoch`), Titelwechsel oder manueller Re-Scan (`[ ↻ ]`) eintritt. Im eingeklappten Diagnose-Drawer sind zusätzlich `TAB TITLE` und `TRACK` ablesbar.

### 1.3 SSRF-freier Backend-Cover-Proxy (`/api/cover/{cover_id}`)
Würde der Browser Cover-URLs direkt laden, wären breite `img-src`-Ausnahmen oder externe Netzwerk-Leaks im Popup nötig. Würde der Client umgekehrt beliebige URLs an das Backend übergeben, entstünde eine **Server-Side Request Forgery (SSRF)**-Lücke.

Chromaflow löst beides über **opake Server-Tokens**:
1. Nur vom Backend selbst gefundene Cover-URLs (Shazam `coverart`/`coverarthq`/`share.image`, normalisiert auf max. `400x400`, mit iTunes-Fallback) werden gegen eine **strikte HTTPS-Host-Allowlist** (`*.mzstatic.com`, `*.shazam.com`) geprüft (keine IP-Literale, keine Userinfo `@`, kein abweichender Port).
2. `CoverProxyCache` erzeugt daraus ein 24-stelliges SHA-256-Hex-Token (`cover_id`) und liefert `/api/cover/<cover_id>` an die Extension.
3. Beim Abruf lädt das Backend das Bild einmalig mit `follow_redirects=False` (max. 2 gegen dieselbe Allowlist geprüfte Redirects), einem `2 MiB`-Limit und **Magic-Byte-Prüfung** (nur JPEG, PNG, WebP — kein SVG/HTML) in einen begrenzten In-Memory-LRU-Cache (`64` Einträge, `15 Min.` TTL).

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### 2.1 Entkoppelte Architektur & gemeinsamer Ringpuffer (`backend/main.py`, `backend/buffer.py`)
- `POST /api/analyze` und `POST /api/identify` teilen sich denselben `AudioBufferManager`, laufen aber über getrennte Semaphoren (`_analysis_semaphores` vs. `_identify_semaphores`, je max. `4` parallele Tasks). Dadurch verzögert externe Netzwerk-IO (`shazamio` / `httpx`) niemals den `1.5 s`-DSP-Takt.
- `AudioBufferManager.get_session_snapshot(session_id)` liest unter `threading.Lock` den aktuellen Float32-Puffer, Sample-Rate, Dauer und `StreamSmoother.regime_epoch`, **ohne** den Pufferzustand zu mutieren.
- `StreamSmoother` ([smoother.py](../../backend/dsp/smoother.py)) inkrementiert `_regime_epoch` bei bestätigtem Key-Switch, BPM-Regime-Switch, Oktav-Switch oder Stille-Reset nach vorherigem Lock.

### 2.2 Titel-Normalisierung & Token-Scoring (`backend/metadata/title_parser.py`, `providers.py`)
- `parse_tab_title()` nutzt vorkompilierte Reguläre Ausdrücke (`re.compile`), um Notification-Zähler (`(2) `), Play-Symbole (`▶ `), iterative Plattform-Suffixe (`- YouTube`, `| SoundCloud`, `• Spotify`) und Klammer-Rauschen (`(Official Video)`, `[4K]`) abzutrennen und `Artist - Title` bzw. `Title by Artist` zu zerlegen.
- `_normalize_text()` zerlegt Unicode via `unicodedata.normalize("NFKD", ...)` und entfernt kombinierende Diakritika (`unicodedata.combining`), bevor Stoppwörter gefiltert und Mengen-Schnittmengen (`query_tokens & candidate_tokens`) berechnet werden.

### 2.3 Bounded LRU-Proxy & Magic-Byte-Validierung (`backend/metadata/cover_proxy.py`)
- `CoverProxyCache` nutzt `collections.OrderedDict` mit `move_to_end(...)` und `popitem(last=False)` für $O(1)$-LRU-Verdrängung.
- Streaming-Download via `async with client.stream("GET", current_url) as resp:` bricht sofort ab, sobald `len(buf) > self.max_bytes`, und prüft anschließend die binären Header-Bytes (`\xff\xd8\xff` / `\x89PNG\r\n\x1a\n` / `RIFF....WEBP`).

### 2.4 Extension-Datenfluss & IDEA-01 (`track_recognizer.js`, `background.js`, `popup.js`)
- `extension/manifest.json` ergänzt ausschließlich `"activeTab"` (strikt kein `"tabs"`), sodass `popup.js` beim Klick über `chrome.tabs.query` einmalig `tab.title` lesen und `background.js` laufende Titelwechsel des gecapturten Tabs (z. B. in YouTube-Playlists) über `chrome.tabs.onUpdated` live per `UPDATE_TAB_TITLE` nachführen kann.
- `createTrackRecognizer()` in [track_recognizer.js](../../extension/offscreen/track_recognizer.js) läuft im Offscreen Document mit derselben ephemeren `dispatcher.sessionId`, wartet nach einem Titelwechsel `5.5 s` (damit das `6.0 s`-Shazam-Fenster den neuen Song statt des alten enthält), plant gedrosselte Regime-Switches verzögert nach, prüft Cover-URLs lokal über `validateCoverProxyUrl()` gegen `^/api/cover/[a-f0-9]{24}$` und räumt bei `stop()` laufende `AbortController`-Requests sowie Timer sauber ab.
- `popup.js` erzeugt `#hero-cover-img` dynamisch über `document.createElement("img")` (ohne `innerHTML`) und fällt über `img.onerror` automatisch auf das lokale Studio-SVG zurück.
