# Konzept 12: Harmonic Matching Engine, Indizierte SQLite-Datenbank & Sichere Plattform-Links

Dieses Dokument beschreibt die mathematischen, musikalischen, datenbanktechnischen und sicherheitsrelevanten Grundlagen von **Etappe 4.2 (Matching-Tracks-Engine & Plattform-Links)** in Chromaflow.

---

## 1. Theoretische & Mathematische Grundlagen

### 1.1 Architektur- & Datenfluss-Überblick

```mermaid
flowchart LR
    subgraph Import ["Einmaliger Offline-Import (WSL2)"]
        Dataset["Hugging Face CSV\n(~114k Tracks, 125 Genres)"]
        Importer["scripts/import_tracks_db.py\n(csv + sqlite3 + Deduplizierung)"]
        DB["data/tracks.db (gitignored)\nB-Tree-Index (camelot, bpm, popularity)"]
        Dataset --> Importer --> DB
    end

    subgraph Backend ["FastAPI Backend (:8000)"]
        API["POST /api/matches"]
        Repo["TrackCatalogRepository\n(SQLite Read-Only + Seed-Fallback)"]
        Engine["TrackMatchingEngine\n(Scoring + Genre-Kohärenz + Shuffle)"]
        Links["build_platform_links\n(HTTPS Host-Allowlist)"]
        API --> Engine
        Engine --> Repo
        DB -.->|"primär (< 5 ms)"| Repo
        Engine --> Links
    end

    subgraph Popup ["Chromium MV3 Popup (380 × max 580 px)"]
        Client["match_client.js\n(Query-Key & AbortController)"]
        Guard["platform_links.js\n(URL-Allowlist & createElementNS SVG)"]
        UI["Scrollbare Liste + Shuffle-Button"]
        Client --> UI
        Guard --> UI
    end

    Client -->|"JSON: bpm, key, genre, variation_seed"| API
    API -->|"JSON: matches[], catalog_source/size"| Client
```

---

### 1.2 Harmonische Kompatibilität auf dem Camelot-Rad (Quintenzirkel)

Die **24 westlichen Dur- und Moll-Tonarten** lassen sich bijektiv auf das kreisförmige **Camelot-Rad** (`1`–`12`, Ring `A` = Moll, Ring `B` = Dur) abbilden. Zwei Nachbarschritte entlang des Kreises entsprechen genau einer **reinen Quinte** (`±7` Halbtöne) — sie teilen **6 von 7 Tönen** der Tonleiter und erzeugen beim DJ-Übergang keine Dissonanzen.

Für eine erkannte Koordinate $(n, r)$ mit $n \in \{1, \dots, 12\}$ und Ring $r \in \{A, B\}$ definiert Chromaflow folgende harmonische Relationen samt Gewichtungsscore $S_{\text{camelot}}$:

| Relation | Formel (modulo 12) | Musikalische Bedeutung | Score $S_{\text{camelot}}$ |
| :--- | :--- | :--- | :---: |
| `same` | $(n, r)$ | Identische Tonart | `1.00` |
| `-1` / `+1` | $((n \pm 1 - 1) \bmod 12 + 1,\; r)$ | Nachbar im Quintenzirkel (Subdominante / Dominante) | `0.88` |
| `parallel` | $(n, \bar{r})$ | Relative Dur-/Moll-Parallele (identischer Tonvorrat) | `0.82` |
| `energy_boost` | $((n + 1) \bmod 12 + 1,\; r)$ | Ganzton-Modulation (`+2` Schritte, Fallback) | `0.55` |

Spotify-/MIDI-Datensätze kodieren Tonarten als Paar `(pitch_class, mode)` mit $\text{pitch\_class} \in \{0, \dots, 11\}$ (`0 = C`, ..., `11 = B`) und $\text{mode} \in \{0=\text{Minor}, 1=\text{Major}\}$. Beim Datenbank-Import werden diese direkt in kanonische Namen (`"A Minor"`) und Camelot-Codes (`"8A"`) normalisiert.

---

### 1.3 BPM-Korridor, Half-/Double-Time & Multi-Faktor-Scoring

Ein DJ-Pitchfader deckt ohne hörbare Klangverfärbung typischerweise **`±3 %`** Tempo-Anpassung ab (erweitert bis `±6 %`). Für eine Abfrage-BPM $b_q$ und Kandidaten-BPM $b_c$ berechnet sich die relative Abweichung:

$$\delta = \frac{|b_c - b_q|}{b_q}$$

- **Primärkorridor ($\delta \le \tau$, Standard $\tau = 0.03$):**
  $$S_{\text{bpm}} = 1.00 - 0.28 \cdot \frac{\delta}{\tau} \in [0.72,\, 1.00]$$
- **Erweiterter Korridor ($\tau < \delta \le \max(0.06, 2\tau)$):** linearer Abfall von `0.68` auf `0.25`.
- **Half-/Double-Time-Brücke:** Falls $b_c \cdot 0.5$ oder $b_c \cdot 2.0$ innerhalb von $\tau$ um $b_q$ liegt (z. B. `174 BPM` Drum & Bass ↔ `87 BPM` Hip-Hop/Halftime), gilt $S_{\text{bpm}} = 0.65 \cdot (1.00 - 0.25 \cdot \delta_{\text{scaled}}/\tau)$.

Der Gesamtscore kombiniert alle verfügbaren Signale linear auf $[0.0, 1.0]$:

$$S_{\text{total}} = 0.45 \cdot S_{\text{camelot}} + 0.30 \cdot S_{\text{bpm}} + 0.15 \cdot S_{\text{genre}} + 0.10 \cdot \frac{\text{popularity}}{100}$$

Ist ein Genre bekannt und existieren mindestens `limit` genre-verwandte Treffer ($S_{\text{genre}} \ge 0.45$), wird der Kandidaten-Pool gezielt auf genre-kohärente Tracks eingegrenzt, damit z. B. bei *Tech House* keine stilfremden Genres im Shuffle auftauchen.

---

### 1.4 Gewichtetes Sampling ohne Zurücklegen (Efraimidis–Spirakis) & Diversität

Um bei einer großen Datenbank (~77.000+ Tracks) nicht statisch immer dieselben 8 Top-Treffer anzuzeigen, kombiniert die Engine drei Mechanismen:

1. **Artist-Diversität:** Aus dem gerankten Kandidaten-Pool wird pro Haupt-Artist (normalisiert vor `,`, `;`, `&`, `feat.`) maximal **1 Track** pro Ergebnisliste zugelassen.
2. **Exclude-Rotation (`exclude_ids`):** Das Popup merkt sich zuletzt angezeigte Track-IDs (bis 48 Einträge) und schließt sie beim Shuffle-Klick gezielt aus.
3. **Efraimidis–Spirakis Weighted Reservoir Key:** Für jeden Kandidaten $i$ mit Score $s_i$ und deterministischer Zufallszahl $u_i \sim \mathcal{U}(0,1)$ (geseedet via `variation_seed`) wird der Schlüssel

$$k_i = u_i^{\,1 / \max(s_i^3,\, 0.05)}$$

berechnet. Die kubische Gewichtung $s_i^3$ bevorzugt weiterhin die harmonisch stärksten Tracks, ermöglicht aber reproduzierbare, abwechslungsreiche Ziehungen aus den Top-120-Kandidaten.

---

### 1.5 B-Tree-Index-Performance in SQLite

Ohne Index müsste eine Abfrage über ~77.000 Tracks einen *Full Table Scan* durchführen. Der zusammengesetzte B-Tree-Index

```sql
CREATE INDEX idx_tracks_camelot_bpm_pop
ON tracks (camelot, bpm, popularity DESC);
```

ermöglicht es SQLite, bei `WHERE camelot IN (...) AND (bpm BETWEEN ? AND ?)` gezielt wenige B-Tree-Blattseiten anzuspringen (`SEARCH tracks USING INDEX`). Die Abfragelatenz liegt typischerweise bei **1–3 ms** bei praktisch **0 MB permanentem Python-Heap-Bedarf**.

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### 2.1 Read-Only SQLite & automatischer Hot-Reload-Check (`backend/matching/catalog.py`)
- **URI Read-Only Mode:** `sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)` garantiert auf OS-/SQLite-Ebene, dass das laufende API-Backend niemals schreibend auf `data/tracks.db` zugreifen kann.
- **Zero SQL Injection:** Alle Filterwerte (`camelot`-Codes, `bpm`-Grenzen, `limit`) werden ausnahmslos über `?`-Platzhalter (`conn.execute(sql, params)`) gebunden — es werden niemals Nutzer-Strings in SQL interpoliert.
- **Hot-Detection via `st_mtime_ns`:** `_refresh_sqlite_status()` vergleicht den Nanosekunden-Zeitstempel von `data/tracks.db`. Wird `scripts/import_tracks_db.py` während eines laufenden Servers ausgeführt (atomarer Austausch per `os.replace()`), schaltet das Backend ohne Neustart von `"seed"` auf `"sqlite"` um.
- **Non-Blocking ASGI:** In `backend/main.py` läuft `matching_engine.find_matches(...)` innerhalb von `await asyncio.to_thread(...)`, sodass Dateisystem-I/O den FastAPI-Event-Loop nicht blockiert.

### 2.2 Atomarer CSV-zu-SQLite-Importer (`scripts/import_tracks_db.py`)
- **Keine neuen Fremd-Abhängigkeiten:** Für lokale CSV-Importe (`--csv`) nutzt das Skript ausschließlich die Python-Standardbibliothek (`csv`, `sqlite3`, `unicodedata`); `httpx` wird erst lazy innerhalb von `download_dataset_csv()` importiert.
- **Deduplizierung & Schema-Kompaktheit:** Duplikate über `(normalized_title, primary_artist)` behalten gezielt den Eintrag mit der höheren `popularity`. Dadurch schrumpfen 114.000 Rohzeilen auf ~77.148 eindeutige Tracks (~14,5 MiB auf Disk).
- **Atomares Schreiben:** Der Importer schreibt zuerst nach `data/tracks.db.tmp`, erzeugt die Indizes, führt `ANALYZE` für den SQLite-Query-Planner aus und tauscht die Datei erst nach vollständigem Commit per `os.replace()` aus.

### 2.3 Defense-in-Depth Plattform-Links & CSP-sichere SVG-Icons (`backend/matching/links.py`, `extension/shared/platform_links.js`)
- **Doppelte Host-Allowlist:** Sowohl das Backend (`urlsplit`) als auch das Frontend (`new URL`) prüfen strikt:
  1. Protokoll exakt `https:` (blockt `http:`, `javascript:`, `data:`),
  2. keine eingebetteten Credentials (`username`/`password`), kein fremder Port,
  3. Host exakt in `{"open.spotify.com", "www.youtube.com", "soundcloud.com"}` (blockt Spoofing wie `open.spotify.com.evil.example`).
- **Spotify Direct-Track-ID vs. Search-Fallback:** Validiert `SPOTIFY_TRACK_ID_RE = ^[A-Za-z0-9]{22}$` → erzeugt direkte Track-URLs (`https://open.spotify.com/track/<id>`), fällt bei fehlender oder ungültiger ID sicher auf `https://open.spotify.com/search/<encoded>` zurück.
- **XSS- & CSP-konforme SVGs:** `createPlatformIconSvg()` erzeugt alle `<svg>`-, `<path>`-, `<circle>`-, `<rect>`-, `<polygon>`- und `<line>`-Elemente über `document.createElementNS("http://www.w3.org/2000/svg", ...)` — null `innerHTML`, null externe Icon-CDNs.
- **Sichere Tab-Navigation:** Jeder Link wird mit `target="_blank"` und `rel="noopener noreferrer"` gerendert (keine neue Manifest-Permission erforderlich).

### 2.4 On-Demand Popup-Client, DB-Anker & Anti-Zappel-Lock (`extension/shared/match_client.js`, `extension/popup.js`)
- **0 % Hintergrund-Traffic:** `createMatchClient()` lebt ausschließlich im Popup-Lebenszyklus (`pagehide` → `matchClient.abort()`). Bei geschlossenem Popup finden keinerlei `/api/matches`-Anfragen statt.
- **Catalog-Track-Anker (`find_track`):** Sobald Shazam oder der Tab-Titel einen Song erkennt, sucht [catalog.py](../../backend/matching/catalog.py) diesen Titel + Artist zuerst über den `title_norm`-B-Tree-Index in `data/tracks.db` (tolerant gegenüber `(Radio Edit)`/`- Remastered`, strikt beim Artist). Bei einem Treffer (`anchor_source: "catalog_track"`) nutzt Chromaflow die stabilen Katalog-Werte (`BPM`, `Key`, `Genre`) sowohl für die Matching-Suche als auch für die Track-Hero-Badges.
- **Anti-Zappel-Lock (`shouldFetchMatches`):**
  - *Bekannter Song:* Die geladene Matching-Liste wird auf `(title, artist)` **gelockt** — leichte Live-DSP-Schwankungen während Breakdowns lösen keine neuen Fetches aus. Aktualisiert wird nur bei Songwechsel, Track-Upgrade (`tab_title` → `fingerprint`) oder explizitem **Shuffle-Klick**.
  - *Unbekannter Song / DJ-Set:* Aktualisiert frühestens alle `6 s` und nur bei echtem Tempo- (`≥ 3 %` / `≥ 3 BPM`) oder stabilem Tonart-Wechsel.
- **Monotone Sequenznummer + `AbortController`:** Jede neue Anfrage bricht eine eventuell noch offene Vorgängeranfrage ab und verwirft verspätete Antworten über `mySeq !== requestSeq` (`{ ok: false, stale: true }`).
