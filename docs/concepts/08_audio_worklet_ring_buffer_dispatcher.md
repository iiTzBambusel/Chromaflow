# Konzept 08: AudioWorklet PCM-Abgriff, Sliding-Window-Ringpuffer & Streaming-Dispatcher

Dieses Dokument erklärt Architektur, Signalverarbeitung und programmtechnische Umsetzung von **Etappe 2.3**: Wie rohe PCM-Samples aus dem Tab-Audio ohne hörbare Knackser im Web-Audio-Thread abgegriffen, in einem dynamischen 5-Sekunden-Ringpuffer gesammelt, per Anti-Aliasing auf `22.05 kHz` heruntergerechnet, als 16-Bit-WAV verpackt und robust an das FastAPI-Backend gestreamt werden.

---

## 1. Theoretische & architektonische Grundlagen

### Warum `AudioWorkletNode` statt `ScriptProcessorNode`?
In älteren Web-Audio-Anwendungen wurde Audio über `ScriptProcessorNode` auf dem Browser-Main-Thread eingesammelt. Das hatte zwei gravierende Nachteile:
1. **Main-Thread-Blockaden:** Jedes DOM-Rendering oder JSON-Parsing kann Audio-Callbacks verzögern und hörbare Aussetzer („Clicks & Pops“) im Passthrough erzeugen.
2. **Deprecated API:** Chromium stuft `ScriptProcessorNode` als veraltet ein.

Ein **`AudioWorkletNode`** ([pcm_worklet.js](../../extension/offscreen/pcm_worklet.js)) läuft hingegen isoliert im dedizierten **Audio-Rendering-Thread** auf festen 128-Sample-Blöcken (*Render Quanta*). Erst nachdem jeweils `4096` Mono-Samples gesammelt wurden, übergibt der Worklet das Array über einen **Transferable `ArrayBuffer`** (Zero-Copy-Eigentumsübertragung) an das Offscreen Document.

### Warum ein `GainNode (gain = 0)` im Worklet-Zweig?
Chromium arbeitet im Web-Audio-Graphen *pull-basiert*: Knoten, deren Ausgang nicht bis zum `AudioDestinationNode` verdrahtet ist, werden je nach Browser-Optimierung teilweise gar nicht oder unregelmäßig gerechnet. Damit der hörbare Tab-Ton völlig unverändert bleibt (`sourceNode -> audioContext.destination`), hängt der Worklet über einen stummgeschalteten Senken-Pfad parallel:

```text
sourceNode ──▶ audioContext.destination           (100 % unveränderter Passthrough)
    │
    └──▶ AudioWorkletNode ──▶ GainNode(gain=0) ──▶ audioContext.destination
```

So zieht Chromium bei jedem Render-Quantum zuverlässig `process()` im Worklet durch, ohne die Lautstärke zu verdoppeln oder Störgeräusche auf die Lautsprecher zu geben.

### Dynamische Sample-Rate (bis 96 kHz) & Resampling auf `22.05 kHz`
Unter Windows laufen viele Audio-Interfaces mit **`48 kHz`** oder **`96 kHz`** (`AudioContext.sampleRate`). Würden `96 kHz` unbesehen ans Backend geschickt, entstünden drei Probleme:
- **Hohes Datenvolumen:** `96 kHz` erzeugt mehr als die vierfache Byte-Menge gegenüber `22.05 kHz`.
- **Unscharfe Frequenz-Bins in der Tonarterkennung:** Der Backend-`key_detector.py` arbeitet mit `n_fft = 8192`. Die Frequenzauflösung pro Bin beträgt:
  $$\Delta f = \frac{f_s}{N_{\text{FFT}}}$$
  Bei $f_s = 96000\,\text{Hz}$ ist ein Bin $\approx 11.72\,\text{Hz}$ breit — im Bassbereich ($80\text{–}130\,\text{Hz}$) liegen benachbarte Halbtöne nur ca. $5\text{–}8\,\text{Hz}$ auseinander und verschmieren in denselben Bin. Bei $f_s = 22050\,\text{Hz}$ schrumpft $\Delta f$ auf scharfe **$2.69\,\text{Hz/Bin}$**.
- **Unübliche DAC-Raten (z. B. `88.2 kHz` oder `192 kHz`):** Das Backend akzeptiert nur `ALLOWED_SAMPLE_RATES`. Durch Herunterrechnen im Browser werden auch exotische Hardware-Raten kompatibel.

Beim Herunterrechnen greift das **Nyquist-Shannon-Abtasttheorem**: Vor der Dezimierung auf `22.05 kHz` müssen alle Frequenzen oberhalb der neuen Nyquist-Grenze ($11.025\,\text{kHz}$) per Tiefpassfilter entfernt werden, sonst klappen sie als **Aliasing-Artefakte** falsch ins hörbare Band zurück. Chromiums nativer `OfflineAudioContext` ([pcm_buffer.js](../../extension/offscreen/pcm_buffer.js)) führt diesen Anti-Aliasing-Sinc-Filter in C++ automatisch aus, bevor die Bytes in einen 44-Byte-RIFF/WAVE-Header (PCM 16-Bit Mono, Little-Endian) verpackt werden.

```mermaid
flowchart LR
    subgraph AudioThread ["Audio-Rendering-Thread (z. B. 96 kHz Stereo)"]
        Src["MediaStreamAudioSourceNode"]
        Dest["AudioDestinationNode (Hörbar)"]
        Worklet["ChromaflowPcmProcessor (Mono-Downmix · 4096er Batches)"]
        Mute["GainNode (gain = 0)"]
        Src --> Dest
        Src --> Worklet --> Mute --> Dest
    end

    subgraph OffscreenMain ["Offscreen Document (offscreen.js / pcm_buffer.js)"]
        Ring["PcmRingBuffer (5s Sliding Window · dyn. Kapazität)"]
        Resample["OfflineAudioContext (Anti-Aliasing -> 22.05 kHz)"]
        Wav["encodeWavPcm16 (44-Byte RIFF/WAVE + Int16)"]
        Worklet -->|"Transferable ArrayBuffer"| Ring
        Ring -->|"Delta (1.5s) oder Full-Window (5s)"| Resample --> Wav
    end

    subgraph Network ["HTTP Dispatcher (analysis_dispatcher.js)"]
        UUID["session_id = crypto.randomUUID()"]
        Post["POST /api/analyze?session_id=...&reset=..."]
        Del["DELETE /api/sessions/{session_id}"]
        Wav --> Post
        UUID -.-> Post
        UUID -.-> Del
    end
```

### Zusammenspiel Frontend-5s-Ringpuffer & Backend-10s-Ringpuffer
Um sowohl **schnelle Erst-Ergebnisse** als auch **lückenlose Ausfallsicherheit** zu erreichen, trennt Chromaflow zwischen normalem Delta-Betrieb und Reconnect-Betrieb:

```mermaid
sequenceDiagram
    participant Ring as "PcmRingBuffer (5s, Browser)"
    participant Disp as "AnalysisDispatcher"
    participant API as "FastAPI /api/analyze (10s Ringpuffer)"
    participant SW as "background.js & Storage"

    Note over Ring,API: "Start & Normalbetrieb (alle 1.5 s)"
    Ring->>Disp: "1.5 s Delta (reset=true beim ersten Chunk)"
    Disp->>API: "POST ?session_id=UUID&reset=true"
    API-->>Disp: "{status: 'buffering', key: 'A Minor', bpm: null}"
    Disp->>SW: "ANALYSIS_UPDATE -> Popup: Puffert…"

    Ring->>Disp: "nächste 1.5 s Delta (reset=false)"
    Disp->>API: "POST ?session_id=UUID&reset=false"
    API-->>Disp: "{status: 'ok', bpm: 128.0, key: 'A Minor'}"
    Note over Ring: "acknowledge(targetAck) erst nach HTTP 200"

    Note over Disp,API: "Backend offline / HTTP 503"
    Disp->>API: "POST -> Fehler / 503"
    Disp->>Disp: "needsReset = true, Exponential Backoff (1s -> 2s -> 4s -> max 15s)"
    Disp->>SW: "ANALYSIS_UPDATE (reconnecting, letzter Key/BPM bleibt sichtbar)"

    Note over Ring,API: "Recovery nach Reconnect"
    Ring->>Disp: "komplettes aktuelles 5s-Fenster"
    Disp->>API: "POST ?session_id=UUID&reset=true"
    API-->>Disp: "{status: 'ok', bpm: 128.0, key: 'A Minor'}"
```

### Fehlerklassifizierung & Security by Design
Der Dispatcher ([analysis_dispatcher.js](../../extension/offscreen/analysis_dispatcher.js)) trennt strikt zwischen transienten Netzproblemen und harten Client-/Sicherheitsfehlern:
- **Retryable (`RECONNECTING` mit Exponential Backoff):** Netzwerkfehler (`TypeError`), Timeout (`AbortError` nach `8000 ms`), `HTTP 503` / `5xx` / `429` (inkl. `Retry-After`-Header) sowie kaputtes JSON.
- **Fatal (`ERROR`, sofortiger Dispatcher-Stopp ohne Endlos-Retry):** `HTTP 400` (ungültige WAV/Parameter), `HTTP 403` (CORS-/Origin-Blockade), `HTTP 413` (`> 10 MiB` Upload-Limit — inklusive lokalem Vorab-Check vor `fetch`). Der hörbare Tab-Passthrough läuft unabhängig weiter.
- **Kryptografische Session-ID:** `crypto.randomUUID()` erzeugt pro Capture eine nicht erratbare UUIDv4, bleibt rein im Arbeitsspeicher des Offscreen Documents (keine Persistenz in `chrome.storage.local`) und wird beim Stoppen über `DELETE /api/sessions/{session_id}` abgeräumt.

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### A. Zero-Copy-Transfer im Audio-Thread ([pcm_worklet.js](../../extension/offscreen/pcm_worklet.js))
```javascript
if (this._offset >= this._chunkSize) {
  const out = this._buffer;
  this._buffer = new Float32Array(this._chunkSize);
  this._offset = 0;
  // Transfer ownership to avoid copying on every chunk.
  this.port.postMessage(out, [out.buffer]);
}
```
* **Transferable `ArrayBuffer` (`[out.buffer]`):** Das zweite Argument von `postMessage` übergibt den Speicherblock ohne Byte-Kopie an den Empfänger. Weil `out.buffer` danach im Worklet *detached* (ungültig) ist, muss unmittelbar vorher `this._buffer = new Float32Array(this._chunkSize)` für die nächste Sammlung alloziert werden.
* **Leere Inputs nicht überspringen:** Wenn ein pausierter Browser-Tab temporär keine aktiven Input-Kanäle liefert (`!hasInput`), schreibt `process()` exakt `frameCount` Nullen (`0`). Dadurch wandert Stille zeitnah in den Ringpuffer und das Backend erkennt zuverlässig `status: "silent"`.

### B. Lückenlose Delta-Buchhaltung im `PcmRingBuffer` ([pcm_buffer.js](../../extension/offscreen/pcm_buffer.js))
```javascript
extractPending({ forceFullWindow = false, minDurationSec = 0.5 } = {}) {
  const pending = this._totalWritten - this._ackedTotal;
  const minSamples = Math.max(1, Math.round(this.sampleRate * minDurationSec));
  const overflowed = pending > this.capacity;
  const useFullWindow = Boolean(forceFullWindow) || overflowed;
  ...
```
* **Monotone Zähler (`_totalWritten` / `_ackedTotal`):** Während ein `fetch()`-Request zum Backend unterwegs ist, drückt der Worklet kontinuierlich neue Samples in den Ringpuffer. Würde der Puffer beim Absenden einfach „geleert“, ginge alles verloren, was während des Uploads ankommt — oder bei einem Fehler wäre der Chunk weg. Stattdessen merkt sich `extractPending()` den aktuellen Stand `targetAck = this._totalWritten` und verschiebt `_ackedTotal` erst dann per `acknowledge(targetAck)`, wenn der Server mit HTTP `200` und gültigem JSON geantwortet hat.
* **Zweigeteiltes `TypedArray.set(subarray)`:** Beim Lesen und Schreiben über die Ringgrenze hinweg kopiert `subarray()` ohne Zwischenallokation direkt zwei Speicherbereiche (`firstPart` bis Pufferende, `remaining` ab Index `0`).

### C. Little-Endian RIFF/WAVE-Encoding per `DataView` ([pcm_buffer.js](../../extension/offscreen/pcm_buffer.js))
```javascript
writeAscii(view, 0, "RIFF");
view.setUint32(4, 36 + dataByteLength, true);
writeAscii(view, 8, "WAVE");
...
const clamped = Number.isFinite(raw) ? Math.max(-1, Math.min(1, raw)) : 0;
const scaled =
  clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
const pcm16 = Math.max(-32768, Math.min(32767, scaled));
view.setInt16(44 + i * 2, pcm16, true);
```
* **Warum `DataView(..., true)`:** Das WAV/RIFF-Format verlangt strikt **Little-Endian**-Bytereihenfolge. `DataView` garantiert portables Little-Endian-Schreiben über das Flag `true`, unabhängig von der CPU-Architektur.
* **Asymmetrische Int16-Skalierung & `NaN`-Guard:** Negative Float32-Samples reichen bis `-1.0` (`-32768`), positive bis `+1.0` (`+32767`). Nicht-endliche Werte (`NaN`/`Infinity`) werden vorab auf `0` abgefangen, um Überläufe im WAV-Parser des Backends sicher auszuschließen.

### D. Single-Flight-Dispatcher & Stale-Update-Guard ([analysis_dispatcher.js](../../extension/offscreen/analysis_dispatcher.js), [background.js](../../extension/background.js))
* **Rekursives `setTimeout` statt `setInterval`:** Der nächste Zyklus wird erst geplant, nachdem der laufende Upload samt Backoff oder Erfolg abgeschlossen ist — dadurch stauen sich bei langsamem Backend niemals parallele Requests auf.
* **Abgesicherter Lebenszyklus (`AbortController` & `stopPromise`):** `stop()` bricht laufende Uploads sofort ab, verhindert über die `if (stopped) return;`-Guards nach jedem `await` späte Fehler-Updates und bündelt mehrfache `stop()`-Aufrufe über `stopPromise` auf genau ein best-effort `DELETE /api/sessions/{sessionId}`.
* **Stale-Update-Guard in [background.js](../../extension/background.js):** `handleAnalysisUpdate()` prüft `captureState.state === "capturing"` und den `tabId`-Abgleich, bevor ein Update in `chrome.storage.local` geschrieben wird — ein bereits unterwegs befindliches Update kann nach Klick auf *Capture stoppen* den Status im Popup nicht nachträglich wieder überschreiben.
