# Konzept 04: Tempo- & BPM-Erkennung (Onset-Envelope & Autokorrelation)

Dieses Dokument erklärt die signalverarbeitungstechnischen und mathematischen Grundlagen, wie Chromaflow aus einem 1D-PCM-Audiosignal das musikalische Tempo in **BPM (Beats Per Minute)** sowie die zugehörige rhythmische Konfidenz berechnet.

---

## 1. Was ist Tempo (BPM) – und warum reichen rohe Amplituden-Peaks nicht?

Das **Tempo** beschreibt die zeitliche Dichte des musikalischen Grundpulses (*Beat*) in Schlägen pro Minute:

$$\text{BPM} = \frac{60}{\Delta t_{\text{Beat}}}$$

Ein Beat-Abstand von $\Delta t_{\text{Beat}} = 0{,}5\text{ s}$ entspricht beispielsweise $120\text{ BPM}$, und $140\text{ BPM}$ entsprechen $\Delta t_{\text{Beat}} \approx 0{,}4286\text{ s}$.

Würde man einfach nach den lautesten Amplitudenspitzen im rohen Zeitsignal suchen, entstünden zwei fatale Probleme:
1. **Schwingungen vs. Schläge:** Eine 440-Hz-Sinuswelle schwingt 440-mal pro Sekunde auf und ab – das hat nichts mit dem musikalischen Rhythmus zu tun.
2. **Dynamische Maskierung:** In einem dichten Track überlagert eine laute, stehende Bassline oder ein Synthesizer-Pad oft den perkussiven Anschlag einer Hi-Hat oder Snare im Zeitbereich.

Deshalb betrachten wir nicht die rohe Wellenform, sondern wie stark sich die **spektrale Energie von Frame zu Frame plötzlich erhöht** (*Transienten* / *Onsets*).

---

## 2. Transienten-Erkennung & Onset-Strength-Envelope

Um rhythmische Anschläge sichtbar zu machen, transformieren wir das Signal zunächst in ein zeitlich aufgelöstes **Log-Mel-Spektrogramm** ($S[m, n]$ in Dezibel, mit Frequenzband $m$ und Zeitframe $n$) bei einer Schrittweite `hop_length = 512`.

### Half-Wave Rectified Spectral Flux
Ein musikalischer Anschlag (*Onset*) äußert sich dadurch, dass in vielen Frequenzbändern gleichzeitig neue Energie **hinzukommt**, während abklingende Töne (negative Differenzen) für den Beat-Start irrelevant sind:

$$O[n] = \sum_{m=0}^{M-1} \max\Big(0,\; S_{\text{dB}}[m, n] - S_{\text{dB}}[m, n - 1]\Big)$$

Die Funktion $\max(0, \cdot)$ heißt **Half-Wave Rectification**: Sie schneidet negative Energieabfälle ab und summiert ausschließlich positive Energieanstiege zu einer kompakten 1D-Kurve – der **Onset-Strength-Envelope** $O[n]$.

### Warum SuperFlux (`max_size=3`)?
Bei reinen Sinustönen oder stehenden Akkorden entstehen durch die endliche FFT-Fensterung minimale Schwebungen zwischen benachbarten Frequenzbins. In einer naiven Spectral-Flux-Berechnung erzeugen diese winzigen Pegelschwankungen scheinbar periodische Zacken in $O[n]$.

Mit `max_size=3` in `librosa.onset.onset_strength` aktiviert man das **SuperFlux-Prinzip** (Böck & Widmer, 2013): Jeder aktuelle Spektralwert wird nicht gegen das exakt gleiche Frequenzband des Vorframes verglichen, sondern gegen das lokale Maximum über 3 benachbarte Frequenzbins. Vibrato und leichte Frequenzschwebungen werden dadurch sauber unterdrückt, während echte perkussive Transienten voll erhalten bleiben.

---

## 3. Autokorrelation über Zeitfenster

Aus der Onset-Hüllkurve $O[n]$ (mit der Frame-Rate $f_{\text{frame}} = \frac{f_s}{\text{hop\_length}}$) wollen wir die dominante Wiederholungsperiode $k^*$ in Frames bestimmen.

```mermaid
flowchart LR
    A["1D PCM Mono Audio\n(Float32, >= 2.0 s)"] -->|"Validierung\n(RMS, Dauer, NaN)"| B["Onset-Strength-Envelope\n(SuperFlux, max_size=3)"]
    B -->|"Mittelwert abziehen +\nAutokorrelation R[k]/R[0]"| C["Periodizitäts-Kurve\n(Lag k -> BPM)"]
    C -->|"Suchbereich 60..200 BPM\n* Log-Normal-Prior (120 BPM)"| D["Optimaler Lag k*\n+ Parabolische Interpolation"]
    D -->|"60 * FrameRate / k_sub\n+ Transienten-Dämpfung"| E["TempoResult\n(bpm, confidence, beat_interval_sec)"]
```

### Zentrierte und normierte Autokorrelation
Die **Autokorrelation** vergleicht die Hüllkurve $O[n]$ mit einer um $k$ Frames (*Lag*) zeitverschobenen Kopie ihrer selbst. Genau wie bei der Tonarterkennung in [Konzept 03](docs/concepts/03_dsp_fourier_chroma_key.md) ziehen wir vorab den Mittelwert ab ($\tilde{O}[n] = O[n] - \bar{O}$), damit ein konstanter Grundpegel die Korrelation nicht künstlich aufbläht:

$$R[k] = \sum_{n} \tilde{O}[n] \cdot \tilde{O}[n + k], \qquad \hat{R}[k] = \frac{R[k]}{R[0]} \in [-1.0, +1.0]$$

Über das **Wiener-Chinchin-Theorem** berechnet `librosa.autocorrelate` diese Summe nicht mit verschachtelten Schleifen in $\mathcal{O}(N^2)$, sondern blitzschnell über die FFT in $\mathcal{O}(N \log N)$.

Jeder Lag $k \ge 1$ entspricht direkt einer Tempo-Hypothese in BPM:

$$\text{BPM}(k) = \frac{60 \cdot f_{\text{frame}}}{k} = \frac{60 \cdot f_s}{k \cdot \text{hop\_length}}$$

---

## 4. Oktav-Mehrdeutigkeit & Log-Normal-Tempo-Prior

Ein streng periodischer 120-BPM-Beat wiederholt sich nach $0{,}5\text{ s}$ – damit aber automatisch auch nach $1{,}0\text{ s}$ (60 BPM) und $1{,}5\text{ s}$ (40 BPM)! Ohne Zusatzwissen könnte das System kaum zwischen 120 BPM (Grundtempo) und 60 BPM (*Half-Time*) unterscheiden.

Deshalb kombinieren wir:
1. **Suchbereich $[60, 200]\text{ BPM}$:** Reale Musik bewegt sich typischerweise zwischen 60 und 200 BPM, sodass Lags außerhalb dieses Intervalls ausgeblendet werden.
2. **Log-Normal Tempo-Prior:** Auf der logarithmischen Oktavskala (Verdopplung = $+1$ Oktave, Halbierung = $-1$ Oktave) gewichten wir die positiven Korrelationswerte mit einer Gauß-Glocke um $\mu = 120\text{ BPM}$ ($\sigma = 1{,}0$ Oktave):

$$w(\text{BPM}) = \exp\!\left(-\frac{1}{2} \left(\frac{\log_2(\text{BPM} / 120{,}0)}{\sigma}\right)^2\right)$$

So gewinnt bei gleicher Korrelation von 120 BPM und 60 BPM eindeutig das musikalisch plausiblere Haupttempo.

---

## 5. Parabolische Peak-Interpolation & Konfidenz-Dämpfung

### Sub-Frame-Genauigkeit per 3-Punkt-Parabel
Bei `sr = 44100 Hz` und `hop_length = 512` beträgt ein Frame $\Delta t \approx 11{,}61\text{ ms}$. Bei höheren Tempi wie 140–174 BPM entspricht ein einziger Frame Unterschied bereits **2 bis 4 BPM** Quantisierungsfehler!

Um zwischen den diskreten Stützstellen zu messen, legen wir eine quadratische Parabel durch den gefundenen Peak $(k^*, y_1)$ und seine beiden Nachbarn $(k^*-1, y_0)$ und $(k^*+1, y_2)$. Das kontinuierliche Maximum verschiebt sich um den Sub-Frame-Offset $\delta \in [-0{,}5, +0{,}5]$:

$$\delta = \frac{1}{2} \cdot \frac{y_0 - y_2}{y_0 - 2 y_1 + y_2}, \qquad k_{\text{sub}} = k^* + \delta$$

Dadurch sinkt der Fehler auf typischerweise **< 0,3 BPM** bei 44,1 kHz.

### Transienten-gedämpfte Konfidenz
Auf einem beatlosen Signal (z. B. einem stehenden Akkord oder reinem 440-Hz-Sinus) hat die Onset-Hüllkurve kaum echte Ausschläge ($\sigma_{\text{onset}} \ll 1$), ihre Restwelligkeit kann jedoch zufällig mit sich selbst korrelieren. Um keine falsche Sicherheit vorzutäuschen, dämpfen wir die rohe Peak-Korrelation über die Streuung $\sigma_{\text{onset}}$ der Onset-Hüllkurve:

$$\text{confidence} = \hat{R}[k^*] \cdot \frac{\sigma_{\text{onset}}^2}{\sigma_{\text{onset}}^2 + \sigma_0^2} \quad (\text{mit } \sigma_0 = 0{,}35)$$

- **Rhythmische Signale** (Click-Tracks, Drums, gezupfte/geschlagene Akkorde) erreichen $\sigma_{\text{onset}} \approx 1{,}5\text{–}4{,}5$, der Faktor liegt bei $\approx 0{,}95\text{–}0{,}99$.
- **Beatloses Audio** (Sinus, stehender Akkord, weißes Rauschen) fällt auf `confidence < 0.10`, ohne einen HTTP-400-Fehler auszulösen.

---

## 6. Programmtechnische Code-Analyse (Code Deep Dive)

Die Implementierung verteilt sich auf die Testsignal-Erzeugung in [`backend/synth.py`](backend/synth.py) und die DSP-Pipeline in [`backend/dsp/tempo_detector.py`](backend/dsp/tempo_detector.py).

### A. Driftfreie Beat-Platzierung in `generate_click_track`
```python
beat_interval_sec = 60.0 / float(bpm)
beat_idx = 0
while True:
    beat_time = beat_idx * beat_interval_sec
    if beat_time >= duration_sec:
        break
    start_idx = int(round(beat_time * sample_rate))
    if start_idx >= total_samples:
        break
    end_idx = min(start_idx + click_len, total_samples)
    signal[start_idx:end_idx] += click[: end_idx - start_idx]
    beat_idx += 1
```
* **Warum `beat_idx * beat_interval_sec` statt fortlaufendem Addieren?** Würde man den Sample-Index bei jedem Schlag ganzzahlig inkrementieren (`idx += round(beat_interval * sr)`), summieren sich Rundungsfehler über längere Tracks auf (*Clock Drift*). Durch Multiplikation mit dem exakten Fließkomma-Intervall und `round(...)` pro Beat bleibt jeder Schlag auf das einzelne Sample exakt.
* **Rand-Slicing (`click[: end_idx - start_idx]`):** Fällt der letzte Click kurz vor das Signalende, schneidet Python den Impuls sauber am Ende von `signal` ab, statt einen `ValueError` wegen ungleicher Array-Längen auszulösen.

### B. SuperFlux-Onset & zentrierte FFT-Autokorrelation
```python
onset_env = librosa.onset.onset_strength(
    y=samples_f32,
    sr=sample_rate,
    hop_length=hop_length,
    max_size=SUPERFLUX_MAX_SIZE,
)
onset_std = float(np.std(onset_env))

onset_centered = onset_env - float(np.mean(onset_env))
ac_centered = librosa.autocorrelate(onset_centered)
```
* **`max_size=3`:** Aktiviert die 3-Bin-Nachbarschaftsfilterung entlang der Frequenzachse im Mel-Spektrogramm.
* **Schutz vor degenerierten DC-Signalen:** Enthält ein Signal konstante Gleichspannung ohne jegliche Änderung (`ac_centered[0] <= 1e-12`), wird Division durch Null sauber abgefangen und direkt `TempoResult(..., confidence=0.0)` zurückgegeben.

### C. Vektorisierter Log-Normal-Prior & Maskierung des Suchbereichs
```python
lags = np.arange(min_lag, max_lag + 1, dtype=np.float64)
candidate_bpms = (60.0 * frame_rate) / lags
prior_weights = _compute_tempo_prior(candidate_bpms, prior_bpm=prior_bpm, prior_std=prior_std)
positive_corr = np.maximum(0.0, ac_corr[min_lag : max_lag + 1])
scores = positive_corr * prior_weights
```
* **NumPy-Broadcasting statt Schleife:** `np.arange` erzeugt alle ganzzahligen Lags im erlaubten Tempo-Korridor `[min_bpm, max_bpm]`. Sowohl die Umrechnung in BPM als auch `_compute_tempo_prior` (`np.log2`, `np.exp`) und das Clipping negativer Korrelationen (`np.maximum(0.0, ...)`) laufen vollständig vektorisiert in C-Geschwindigkeit.
* **`best_lag = min_lag + int(np.argmax(scores))`:** Da `scores` erst bei Index `min_lag` des Autokorrelations-Arrays startet, wird `min_lag` wieder auf den relativen `argmax`-Index aufaddiert, um den echten Lag im Gesamtarray `ac_corr` zu erhalten.

### D. Parabel-Interpolation & unveränderliches `TempoResult`
```python
def _parabolic_peak_offset(values: np.ndarray, peak_index: int) -> float:
    if peak_index <= 0 or peak_index >= len(values) - 1:
        return 0.0

    y0 = float(values[peak_index - 1])
    y1 = float(values[peak_index])
    y2 = float(values[peak_index + 1])

    denom = y0 - 2.0 * y1 + y2
    if denom >= -1e-12:
        return 0.0

    delta = 0.5 * (y0 - y2) / denom
    return max(-0.5, min(0.5, delta))
```
* **Konkavitäts-Guard (`denom >= -1e-12`):** Eine Parabel besitzt nur dann ein echtes Maximum nach oben, wenn die zweite Ableitung $y_0 - 2y_1 + y_2 < 0$ ist. Ist der Peak flach oder kein lokales Maximum, verhindert der Guard fehlerhafte Sprünge und gibt `0.0` zurück.
* **`@dataclass(frozen=True) class TempoResult`:** Wie `KeyResult` ist `TempoResult` unveränderlich (*immutable*) und kapselt neben `bpm` und `confidence` direkt `beat_interval_sec` ($60 / \text{BPM}$) – ideal für das spätere Takt-Pulsieren in der Browser-UI.
