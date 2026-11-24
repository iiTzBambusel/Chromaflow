# Konzept 10: Live-Audio-Optimierung (Overlap-Discard-Resampling, HPSS, `chroma_cqt` & Session-Smoothing)

Dieses Dokument beschreibt die technischen Grundlagen und Optimierungen aus **Etappe 3.1**: Wie reale Browser-Streams (YouTube, SoundCloud, DJ-Sets bis `96 kHz`) ohne Chunk-Klicks resampelt, von Schlagzeug-Transienten getrennt, realistisch mit Konfidenzwerten bewertet und über eine zustandsbehaftete Session-Glättung stabilisiert werden.

---

## 1. Gesamtbild der optimierten Live-Pipeline

```mermaid
flowchart LR
    subgraph Ext ["Chromium Extension (96 / 48 / 44.1 kHz)"]
        Worklet["AudioWorkletNode\n(Mono-PCM)"] --> RingJS["PcmRingBuffer\n(5s + 25ms Pad)"]
        RingJS -->|"gcd-Alignment +\nLeft/Right-Context"| Resample["OfflineAudioContext\n-> 22.05 kHz"]
        Resample -->|"Rand-Trimming\n(Overlap-Discard)"| Wav["16-Bit RIFF/WAV\n(nahtlos)"]
    end

    subgraph API ["FastAPI Backend (WSL2)"]
        Wav -->|"POST /api/analyze\n?session_id=..."| RingPy["AudioBufferManager\n(10s Ringpuffer)"]
        RingPy --> HPSS["HPSS\n(librosa.effects.harmonic)"]
        RingPy --> Onset["SuperFlux Onset +\nAdaptive Hop (~11.6ms)"]
        HPSS --> CQT["chroma_cqt (36 Bins/Okt)\n+ Log-Kompression"]
        CQT --> KeyConf["Key-Korrelation +\nMargin-Kalibrierung"]
        Onset --> BpmConf["Autokorrelation +\nSNR-Kalibrierung"]
        KeyConf --> Smoother["StreamSmoother\n(Hysterese + Oktav-Lock)"]
        BpmConf --> Smoother
    end

    Smoother -->|"ruhiges JSON\n(bpm, key, confidence)"| Ext
```

---

## 2. Theoretische & mathematische Grundlagen

### A. Nahtloses Overlap-Discard-Resampling (`gcd`-Ausrichtung)

Wird ein kontinuierlicher `96 kHz`-Audio-Stream in isolierten `1.5 s`-Blöcken durch `OfflineAudioContext` auf `22.05 kHz` heruntergesampelt, entstehen zwei Fehlerquellen:

1. **Sinc-Filter-Randtransienten:** Ein Anti-Aliasing-Tiefpassfilter benötigt einen zeitlichen Kontext links und rechts jedes Samples. An isolierten Blockgrenzen sieht der Filter implizit Nullen – es entstehen alle `1.5 s` kleine Knackser am Blockanfang und Blockende.
2. **Rationale Rundungsdrift:** Wenn die Blocklänge $N_{\text{src}}$ kein Vielfaches der rationalen Blockgröße ist, erzeugt `round(N_src * 22050 / 96000)` bei jedem Chunk einen minimalen Zeitfehler, der im serverseitigen `10 s`-Ringpuffer als Phasensprung hörbar wird.

**Lösung über exakte rationale Quantelung + Overlap-Discard:**
Für beliebige ganzzahlige Sampleraten $(f_{\text{src}}, f_{\text{dst}})$ kürzt der größte gemeinsame Teiler $g = \gcd(f_{\text{src}}, f_{\text{dst}})$ das Resampling-Verhältnis vollständig:

$$\Delta_{\text{src}} = \frac{f_{\text{src}}}{g}, \qquad \Delta_{\text{dst}} = \frac{f_{\text{dst}}}{g}$$

Für $96000 \to 22050\text{ Hz}$ ergibt sich $g = 150$, also **exakt $\Delta_{\text{src}} = 640$ Samples ($\approx 6{,}67\text{ ms}$) $\leftrightarrow$ $\Delta_{\text{dst}} = 147$ Samples** ohne jeden Rundungsrest.

Beim **Overlap-Discard** wird jeder Kern-Chunk $[a, b)$ beidseitig um ein Schutzpolster $P \approx 25\text{ ms}$ (aufgerundet auf ein Vielfaches von $\Delta_{\text{src}}$) verlängert:
- **Rechter Lookahead ($P$ Samples):** bleibt noch unbestätigt im Browser-Ringpuffer liegen, bis er beim nächsten Zyklus zum Kern wird.
- **Linker Kontext ($P$ Samples):** wird ab dem zweiten Chunk direkt aus der bereits bestätigten Historie im `5 s`-Ringpuffer mitgelesen.

Nach dem Rendern durch `OfflineAudioContext` werden die äußeren $P_{\text{dst}}$ Samples links und rechts abgeschnitten. Alle Filter-Einschwingvorgänge fallen vollständig in den verworfenen Rand; aufeinanderfolgende Kern-Chunks schließen selbst bei konstanter Gruppenlaufzeit des Resamplers **sub-sample-genau phasenstetig** aneinander an.

---

### B. HPSS & Constant-Q-Chromagramm (`chroma_cqt`)

Reale Musik enthält gleichzeitig perkussive Transienten (Kick, Snare, Hi-Hats) und harmonische Strukturen (Bass, Akkorde, Vocals). Im Kurzzeitspektrum unterscheiden sie sich geometrisch:
- **Harmonische Töne** erscheinen als **waagerechte Linien** entlang der Zeitachse.
- **Schlagzeug-Transienten** erscheinen als **senkrechte Linien** über alle Frequenzen.

**HPSS (*Harmonic-Percussive Source Separation*):**
Ein zweidimensionaler Median-Filter entlang der Zeitachse hebt waagerechte Strukturen hervor, während ein Median-Filter entlang der Frequenzachse senkrechte Impulse extrahiert. Mit einer weichen Maske (`margin = 2.0`) trennt `librosa.effects.harmonic` die Begleitharmonie vom Schlagzeug ab – reine Drums ohne Tonhöhe fallen über einen Energie-Schwellenwert (`5 %` des Original-RMS) sicher auf das Originalsignal zurück.

**Warum `chroma_cqt` statt `chroma_stft`?**
Eine lineare STFT verteilt ihre Frequenz-Bins gleichmäßig in Hertz. Bei $f_s = 22050\text{ Hz}$ und $N_{\text{FFT}} = 8192$ beträgt der Abstand $\Delta f \approx 2{,}69\text{ Hz}$ – im tiefen Bassbereich um $C_2 \approx 65{,}4\text{ Hz}$ liegen damit fast zwei Halbtöne in einem einzelnen Bin!
Die **Constant-Q-Transformation (CQT)** arbeitet stattdessen mit **logarithmischem Frequenzraster** (`bins_per_octave = 36`, also exakt `3` Bins pro Halbton von $C_2$ bis $C_8$) und automatischer Tuning-Schätzung (`tuning=None`), sodass selbst leicht gepitchte Tracks ($\pm 25\text{ Cent}$) scharf abgebildet werden. Eine anschließende Log-Kompression $\ln(1 + \gamma \cdot C / C_{\max})$ verhindert, dass ein dominanter Sub-Bass die oberen Terzen für Dur vs. Moll überdeckt.

---

### C. Realistische Confidence-Kalibrierung

Rohe Korrelationswerte unterschätzen auf dichter Musik oft die tatsächliche Sicherheit:
- **Key-Confidence:** Eine gute Pearson-Korrelation liegt auf realem Audio häufig bei `0.45–0.70` (nicht `1.0`). `_calibrate_key_confidence` verbindet eine sättigende Gütekurve $1 - e^{-(r_1 - 0{,}10)/0{,}32}$ mit der Trennschärfe zum zweitbesten Kandidaten ($r_1 - r_2$) und einem Kontrastfaktor auf dem unkomprimierten CQT-Chroma (`CHROMA_CONTRAST_SCALE = 0.08`). Bei Patt-Situationen wie Paralleltonarten (`A Minor` vs. `C Major`) bleibt der Wert ehrlich moderat (`~0.55–0.65`), bei eindeutiger Musik steigt er auf `~0.72–0.92`, während weißes Rauschen unter `0.15` bleibt.
- **Tempo-Confidence & 6s-Tempo-Fenster:** `detect_tempo` analysiert maximal die neuesten **`6,0 s`** (`MAX_TEMPO_WINDOW_SEC`) und bewertet in `_calibrate_tempo_confidence` zusätzlich das **Signal-Rausch-Verhältnis (SNR)** des Gewinner-Peaks gegenüber den Hintergrund-Lags (unter Ausklammerung von Oktav-Vielfachen $0{,}5\times$ / $2\times$), multipliziert mit dem Transienten-Faktor. Dadurch bleiben Sinustöne, liegende Akkorde und Rauschen sicher unter `0.15`, während reale Beats mit `raw_corr ≈ 0.30–0.45` realistische `0.68–0.90` erreichen.

---

### D. Temporale Glättung, Hysterese & Live-UI-Stabilität (`StreamSmoother` & `vu_meter.js`)

Auf Streaming-Ebene stabilisiert `StreamSmoother` (isoliert pro `session_id`) beide Schätzwerte ohne Eingriff in den HTTP-JSON-Vertrag:

1. **Erweiterter metrischer Lock (`0.5x`, `2.0x`, `2/3x`, `3/2x`):** Abweichungen um metrische Verhältnisse ($\pm 6\,\%$) werden in den gelockten Takt zurückgefaltet (verhindert `2:3`- und `1:2`-Drops wie `121 → 81` oder `170 → 86 → 115`). Erst nach `4` aufeinanderfolgenden Bestätigungen wird ein absichtlicher metrischer Wechsel übernommen.
2. **Rolling Median + EMA + koordinierter Songwechsel-Override:** Glättet Mikro-Schwankungen (`±0.35 BPM` Deadband). Ein `2`-Frame-Regime-Switch erkennt echte Songwechsel (`> ±4 %` vom Lock); wechselt zeitgleich die Tonart (`key_switched = True`), wird der BPM-Lock sofort freigegeben, damit ein Songwechsel z. B. von `90 BPM` auf `170 BPM` nicht in der `2x`-Falle hängen bleibt.
3. **24-Key-Score-EMA + Hysterese:** `StreamSmoother` glättet alle 24 Korrelationen exponentiell (`alpha = 0.45`) mit `2`-Frame-Hysterese.
4. **Silent-Boundary-Flush, Breakdown-Hold & ruhiges UI:** Erkennt `AudioBufferManager` eine Pause (`>= 0.9 s` Stille), werden Ringpuffer und Smoother sofort geleert, und stille Chunks werden nicht im Puffer angereichert (führende Lade-Stille `>= 0.1 s` vor einem Neustart wird zusätzlich abgeschnitten). Im Popup bleibt die `24`-Segment-LED-Leiste bei `20 Hz`, während `createDbDisplaySmoother()` die numerische dB-Zahl auf `~5 Hz` (`200 ms`) glättet und feste Badge-Mindestgrößen ein Springen in der `BUFFERING`-Phase verhindern.

---

## 3. Programmtechnische Code-Analyse (Code Deep Dive)

### A. Exaktes Ringpuffer-Slicing mit Lookahead in `extension/offscreen/pcm_buffer.js`
In [`pcm_buffer.js`](../../extension/offscreen/pcm_buffer.js) trennt `extractPending(...)` die **gelesene Fensterlänge** (`startIdx - leftPad` bis `endIdx + rightPad`) sauber vom **bestätigten Fortschritt** (`targetAck: endIdx`):
* **Warum `targetAck = endIdx` statt `_totalWritten`?** Die rechten `rightPadSamples` bleiben unbestätigt im Ringpuffer, sodass der nächste Dispatch-Zyklus sie erneut als linken Kern-Start abholen kann – kein einziges Sample geht verloren oder wird doppelt analysiert.
* **Rückwärtskompatibilität über Default-Parameter:** Mit `contextPadSec = 0` und `alignQuantum = 1` liefert `extractPending()` bit-identische Ergebnisse wie in Etappe 2.3; nur `analysis_dispatcher.js` aktiviert beim Downsampling `RESAMPLE_CONTEXT_PAD_SEC` und `alignment.stepSrc`.

### B. Zweistufiges Key-Frontend & Rückwärtskompatibilität in `backend/dsp/key_detector.py`
In [`key_detector.py`](../../backend/dsp/key_detector.py) nutzt `detect_key` ein `dataclass`-Default (`scores: tuple[float, ...] = ()`) sowie die CQT-Hop-Hilfsfunktion `_resolve_cqt_hop_length`:
* **`2 ** (CQT_N_OCTAVES - 1) = 32`-Ausrichtung:** Librosas Constant-Q-Pyramide halbiert die Samplerate pro Oktave; `hop_length` muss daher durch `32` teilbar sein, sonst bricht `chroma_cqt` mit einem `ParameterError` ab.
* **Kurze Clips (`< 4096` Samples):** Fallen automatisch und geräuschlos auf `chroma_stft` zurück, sodass selbst `0.2 s`-Test-Chunks weiterhin exakt analysiert werden.

### C. Thread-sichere Session-Kopplung in `backend/buffer.py` & `backend/dsp/smoother.py`
* In [`backend/buffer.py`](../../backend/buffer.py) besitzt jeder `_SessionEntry` eine eigene `StreamSmoother`-Instanz (`field(default_factory=StreamSmoother)`).
* **`smooth_session_result(...)` unter `self._lock`:** Die eigentliche schwere DSP-Arbeit (`analyze_audio_samples_with_scores`) läuft weiterhin lock-frei im Worker-Thread (`asyncio.to_thread`), während nur das schnelle `deque`/`np.ndarray`-Update des Smoothers kurz vom Session-Lock geschützt wird.
* **Stateless-Reinheit:** Aufrufe von `POST /api/analyze` ohne `session_id` umgehen sowohl Ringpuffer als auch `StreamSmoother` vollständig und bleiben 100 % reproduzierbar.
