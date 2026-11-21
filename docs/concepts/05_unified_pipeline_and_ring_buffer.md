# Konzept 05: Vereinheitlichte Analyse-Pipeline, Ringpuffer & Non-Blocking ASGI

Dieses Dokument beschreibt die Architektur von **Etappe 1.5**: Wie Tonart- und Tempoerkennung zu einer einheitlichen Analyse-Pipeline verbunden werden, wie ein serverseitiger **Ringpuffer** kontinuierliche Audio-Streams in $\mathcal{O}(C)$ Speicher verwaltet und warum CPU-intensive DSP-Berechnungen in FastAPI aus dem Event-Loop ausgelagert werden müssen.

---

## 1. Vereinheitlichte Analyse-Fassade & Graceful Degradation

In den Etappen 1.3 und 1.4 entstanden zwei spezialisierte Detektoren mit unterschiedlichen Mindestanforderungen an das Eingangssignal:

- **Tonarterkennung (`detect_key`):** benötigt nur wenige STFT-Frames und funktioniert zuverlässig ab ca. **$0{,}2\text{ s}$**.
- **Tempoerkennung (`detect_tempo`):** benötigt mehrere musikalische Beats für die Autokorrelation und fordert mindestens **$2{,}0\text{ s}$** (ideal $5\text{–}10\text{ s}$).

Würde der gemeinsame Endpunkt `POST /api/analyze` bei Chunks unter $2{,}0\text{ s}$ oder bei pausiertem Tab-Audio einen HTTP-400-Fehler werfen, müsste das Browser-Frontend im Normalbetrieb ständig Fehlermeldungen abfangen. Stattdessen unterscheidet die Fassade (`analyze_audio_samples`) zwischen **echten Client-Fehlern (HTTP 400)** und **gültigen Zwischenzuständen (HTTP 200)**:

| Zustand (`status`) | Bedingung | Rückgabe (`key`, `bpm`) | Bedeutung für den Client |
| :--- | :--- | :--- | :--- |
| `"ok"` | $\text{RMS} \ge 10^{-6}$ und $\text{Dauer} \ge 2{,}0\text{ s}$ | `key` + `bpm` | Vollständige Analyse (beide Detektoren aktiv) |
| `"buffering"` | $\text{RMS} \ge 10^{-6}$ und $0{,}2\text{ s} \le \text{Dauer} < 2{,}0\text{ s}$ | `key` gesetzt, `bpm = null` | Stream läuft an; Tonart bereits nutzbar, Tempo wartet auf mehr Puffer |
| `"silent"` | $\text{RMS} < 10^{-6}$ | `key = null`, `bpm = null` | Gültige WAV-Datei ohne hörbares Signal (z. B. pausierter Tab) |

### Konfidenz-Aggregation
Beide Detektoren liefern normierte Konfidenzwerte $c_{\text{key}}, c_{\text{bpm}} \in [0{,}0,\; 1{,}0]$. Die Gesamtkonfidenz im JSON-Vertrag ist deren arithmetischer Mittelwert:

$$c_{\text{gesamt}} = \frac{1}{2} \left(c_{\text{key}} + c_{\text{bpm}}\right)$$

Zusätzlich werden `key_confidence` und `bpm_confidence` getrennt ausgegeben. So erkennt das Frontend sofort, ob beispielsweise ein beatloses Ambient-Pad eine klare Tonart ($c_{\text{key}} \approx 0{,}75$), aber keinen erkennbaren Rhythmus ($c_{\text{bpm}} < 0{,}05$) besitzt.

```mermaid
flowchart LR
    Client["Client / Browser-Tab\n(Multipart oder Raw WAV)"] -->|"POST /api/analyze\n(?session_id, ?reset)"| Endpoint["FastAPI Endpoint\n(backend/main.py)"]
    Endpoint -->|"asyncio.to_thread\n(Worker-Thread)"| Pipeline["WAV-Parser\n(backend/audio.py)"]
    Pipeline -->|"ohne session_id\n(Stateless)"| Facade["analyze_audio_samples\n(backend/dsp/analyzer.py)"]
    Pipeline -->|"mit session_id\n(Stateful)"| Manager["AudioBufferManager\n(backend/buffer.py)"]
    Manager -->|"10s Ringpuffer\nSnapshot-Kopie"| Facade
    Facade -->|"RMS < 1e-6"| Silent["status: 'silent'\n(HTTP 200)"]
    Facade -->|"Dauer < 2.0 s"| Buffering["status: 'buffering'\n(nur Key, HTTP 200)"]
    Facade -->|"Dauer >= 2.0 s"| Ready["status: 'ok'\n(Key + BPM, HTTP 200)"]
```

---

## 2. Ringpuffer-Theorie (Circular Buffer & Sliding Window)

### Warum nicht einfach Arrays mit `np.concatenate` verlängern?
Ein naiver Streaming-Puffer würde bei jedem neuen 1-Sekunden-Chunk alle bisherigen Samples kopieren, den neuen Chunk anhängen und vorne abschneiden. Bei `44100 Hz` und einem 10-Sekunden-Fenster ($C = 441.000$ Float32-Werte $\approx 1{,}68\text{ MB}$) entstünde bei jedem Request unnötiger Allokations- und Kopieraufwand.

Ein **Ringpuffer (Circular Buffer)** belegt stattdessen einmalig ein festes Array der Kapazität $C = \text{round}(T_{\text{max}} \cdot f_s)$ und merkt sich lediglich zwei ganze Zahlen:
- **`_write_pos` ($w \in [0, C - 1]$):** Die Position, an der das nächste Sample geschrieben wird (entspricht dem ältesten überschreibbaren Platz, sobald der Puffer voll ist).
- **`_size` ($s \in [0, C]$):** Wie viele gültige Samples aktuell im Puffer liegen.

### Modulo-Zeigerarithmetik & Wrap-Around
Beim Schreiben eines Chunks der Länge $n < C$ stehen bis zum physischen Array-Ende genau $r = C - w$ Plätze bereit:

1. **Passt der Chunk komplett ($n \le r$):** Ein einziger Schreibvorgang in `buffer[w : w + n]`.
2. **Stößt der Chunk ans Array-Ende ($n > r$ – *Wrap-Around*):** Die ersten $r$ Samples füllen das rechte Ende `buffer[w : C]`, die restlichen $n - r$ Samples klappen an den Anfang `buffer[0 : n - r]` um.

Der neue Schreibzeiger wandert anschließend zyklisch per Modulo-Operator weiter:

$$w_{\text{neu}} = (w + n) \bmod C, \qquad s_{\text{neu}} = \min(C,\; s + n)$$

Sobald der Puffer voll ist ($s = C$), zeigt `w` exakt auf das **älteste** Sample im Ring. Um die zeitlich geordnete Abfolge für `detect_key` und `detect_tempo` auszulesen, reicht das Zusammenfügen von genau zwei zusammenhängenden Speicherblöcken:

$$\text{Chronologisch} = \text{buffer}[w : C] \;\Vert\; \text{buffer}[0 : w]$$

```mermaid
flowchart TB
    subgraph Ring ["Physischer Speicher (Kapazitaet C = 10s)"]
        direction LR
        Left["Index 0 .. w-1\n(Neueste Chunks nach Wrap)"]
        Right["Index w .. C-1\n(Aeltere Chunks vor Wrap)"]
    end
    Right -->|"1. Aeltester Teil zuerst"| Concat["np.concatenate\n(Chronologischer Snapshot)"]
    Left -->|"2. Neuester Teil danach"| Concat
```

### Dualer Modus: Stateless vs. Stateful
- **Stateless (ohne `session_id`):** Ideal, wenn der Client bereits ein eigenes 5–10-Sekunden-Fenster sendet oder einzelne Audio-Clips im Batch analysiert.
- **Stateful (mit `?session_id=...`):** Der Server übernimmt das Sliding Window – ein Client kann beliebig kleine Chunks (z. B. $0{,}5\text{ s}$ oder $1{,}0\text{ s}$) streamen und erhält spätestens ab $2{,}0\text{ s}$ fortlaufend aktualisierte Analysen über die jeweils letzten maximal $10{,}0\text{ s}$.

---

## 3. Session-Lifecycle: Isolation, TTL & LRU-Eviction

Da der Server prinzipiell mehrere Browser-Tabs oder Clients parallel bedienen kann, schützt der `AudioBufferManager` den Arbeitsspeicher durch vier Mechanismen:

1. **Strikte ID-Validierung:** Nur 1–64 Zeichen aus `[A-Za-z0-9._:-]` sind erlaubt (verhindert Path-Traversal, Leerzeichen oder übergroße Schlüssel im RAM).
2. **Automatischer Samplerate-Reset:** Ändert ein Tab die Samplerate (z. B. Wechsel von `44100 Hz` auf `48000 Hz`), wird der alte Puffer automatisch verworfen und sauber neu initialisiert, statt Samples unterschiedlicher Zeitbasen zu mischen.
3. **Inaktivitäts-TTL (`300 s`):** Sessions ohne neuen Request verfallen nach 5 Minuten automatisch.
4. **LRU-Eviction (`max_sessions = 32`):** Wird das Limit gleichzeitiger Sessions erreicht, wird gezielt die am längsten ungenutzte Session (*Least Recently Used*) entfernt.
5. **Explizites Zurücksetzen:** Über `?session_id=...&reset=true` beim `POST` oder gezielt über `DELETE /api/sessions/{session_id}` (z. B. beim Songwechsel oder Schließen eines Tabs).

---

## 4. ASGI Event Loop vs. CPU-bound DSP (`asyncio.to_thread`)

FastAPI basiert auf einer **asynchronen Ereignisschleife (Event Loop)** auf einem einzelnen Haupt-Thread. Asynchrone `async def`-Routen sind extrem effizient beim Warten auf Netzwerk-I/O (`await file.read()`, `await request.body()`).

Berechnungen wie STFT, Chromagramm und Autokorrelation in Librosa/NumPy sind jedoch **CPU-gebunden und synchron**: Würde `analyze_audio_samples(...)` direkt im `async def`-Handler laufen, wäre der gesamte Event Loop während der Berechnung (ca. 30–50 ms pro Request, beim ersten Librosa-Aufruf mehr) blockiert – selbst ein schneller `GET /health`-Check müsste warten.

Durch **`await asyncio.to_thread(...)`** übergibt FastAPI die synchrone Analyse-Pipeline an den Threadpool, während der Event Loop frei bleibt. Damit der Ringpuffer dabei thread-sicher bleibt, gilt eine strikte Trennung:
- **Unter `threading.Lock`:** Nur die reine Schreiboperation in den Ringpuffer und das Erstellen einer **Snapshot-Kopie** (`get_samples()`), was nur Mikrosekunden dauert.
- **Ohne Lock (parallel):** Die anschließende WAV-Auswertung und gesamte DSP-Berechnung auf der eigenen Snapshot-Kopie.

---

## 5. Programmtechnische Code-Analyse (Code Deep Dive)

Die Umsetzung verteilt sich auf vier fokussierte Module: [`backend/buffer.py`](../../backend/buffer.py), [`backend/dsp/analyzer.py`](../../backend/dsp/analyzer.py), [`backend/schemas.py`](../../backend/schemas.py) und [`backend/main.py`](../../backend/main.py).

### A. Zweigeteiltes NumPy-Slicing & Wrap-Around in `AudioRingBuffer`
```python
if n >= self.capacity:
    self._buffer[:] = chunk[-self.capacity :]
    self._write_pos = 0
    self._size = self.capacity
    return

first_part = min(n, self.capacity - self._write_pos)
self._buffer[self._write_pos : self._write_pos + first_part] = chunk[:first_part]
remaining = n - first_part
if remaining > 0:
    self._buffer[:remaining] = chunk[first_part:]

self._write_pos = (self._write_pos + n) % self.capacity
self._size = min(self.capacity, self._size + n)
```
* **Warum `self._buffer[:] = ...` statt `self._buffer = ...`?** Die Slice-Zuweisung `[:]` schreibt direkt in den vorallokierten C-Speicherblock (*in-place*), ohne ein neues Array anzulegen.
* **Sonderfall `n >= self.capacity`:** Sendet ein Client z. B. einen 15-Sekunden-Chunk in einen 10-Sekunden-Puffer, wird einfach das Ende `chunk[-self.capacity :]` übernommen – kein unnötiges mehrfaches Überschreiben im Ring.
* **Defensive Snapshot-Kopie in `get_samples()`:** Sowohl `self._buffer[:self._size].copy()` als auch `np.concatenate(...)` liefern ein frisches NumPy-Array zurück. Selbst wenn ein paralleler Request denselben Puffer sofort weiterbeschreibt, bleiben die Daten für die laufende DSP-Analyse unverändert.

### B. Zeitgesteuerte Eviction & testbare Fake-Clock in `AudioBufferManager`
```python
def __init__(
    self,
    default_max_duration_sec: float = DEFAULT_WINDOW_DURATION_SEC,
    session_ttl_sec: float = DEFAULT_SESSION_TTL_SEC,
    max_sessions: int = DEFAULT_MAX_SESSIONS,
    clock: Callable[[], float] = time.monotonic,
) -> None:
```
* **Dependency Injection der Uhr (`clock=time.monotonic`):** Im Produktivbetrieb misst `time.monotonic` die Zeit unabhängig von Systemuhr-Sprüngen (z. B. NTP/Zeitumstellung). In [`tests/backend/test_buffer.py`](../../tests/backend/test_buffer.py) injizieren wir stattdessen eine `_FakeClock`, sodass TTL-Abläufe (300 s) und LRU-Verdrängungen deterministisch in Millisekunden ohne `time.sleep()` getestet werden.
* **`min(self._sessions, key=lambda sid: self._sessions[sid].last_accessed)`:** Findet bei Erreichen von `max_sessions` in einem Ausdruck genau die Session mit dem ältesten `last_accessed`-Zeitstempel.

### C. Fehlertolerante Orchestrierung in `analyze_audio_samples`
```python
if raw_duration_sec >= TEMPO_MIN_DURATION_SEC:
    try:
        tempo_res = detect_tempo(samples_f32, sample_rate=sample_rate)
        bpm_val = tempo_res.bpm
        bpm_conf = tempo_res.confidence
        status_val = "ok"
    except TempoDetectionError:
        bpm_val = None
        bpm_conf = 0.0
        status_val = "buffering"
```
* **Entkopplung der Einzeldetektoren:** `analyzer.py` übersetzt die internen DSP-Ausnahmen (`KeyDetectionError`, `TempoDetectionError`) sauber in den vereinbarten Zustand (`"buffering"` / `"silent"`), während echte Strukturfehler (leeres Array, 2D-Array, `NaN`, ungültige Samplerate) als `AudioAnalysisError` nach oben gereicht und in FastAPI auf HTTP 400 abgebildet werden.
* **Import von `MIN_DURATION_SEC as TEMPO_MIN_DURATION_SEC`:** Die 2,0-Sekunden-Schwelle wird direkt aus `tempo_detector.py` importiert, sodass es genau eine Single Source of Truth gibt.

### D. Strikter JSON-Vertrag mit Pydantic v2 & `asyncio.to_thread`
```python
class AnalyzeResponse(BaseModel):
    status: AnalysisStatus
    bpm: Optional[float] = Field(default=None, ...)
    key: Optional[str] = Field(default=None, ...)
    confidence: float = Field(..., ge=0.0, le=1.0, ...)
    duration: float = Field(..., ge=0.0, ...)
    key_confidence: float = Field(..., ge=0.0, le=1.0, ...)
    bpm_confidence: float = Field(..., ge=0.0, le=1.0, ...)
    sample_rate: int = Field(..., gt=0, ...)
    session_id: Optional[str] = Field(default=None, ...)
```
* **`response_model=AnalyzeResponse`:** FastAPI validiert jede API-Antwort automatisch gegen das Pydantic-Schema (inklusive Wertebereich `0.0 <= confidence <= 1.0`) und generiert unter `/openapi.json` bzw. `/docs` automatisch eine präzise API-Dokumentation für die spätere Browser-Extension in Phase 2.
* **Klare Async/Sync-Grenze in `backend/main.py`:** `analyze_audio` liest die Bytes asynchron vom Socket (`await file.read()` / `await request.body()`) und übergibt sie dann vollständig an `await asyncio.to_thread(_run_analysis_pipeline, ...)`. Dadurch bleiben I/O-Wartezeiten und CPU-Verarbeitung sauber getrennt.
