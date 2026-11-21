# Konzept 03: Fourier-Transformation, Chromagramme & Tonarterkennung (Key Detection)

Dieses Dokument beschreibt die mathematischen und signalverarbeitungstechnischen Grundlagen, wie aus rohen PCM-Audiosamples die musikalische Tonart (z. B. *C Major*, *A Minor*) berechnet wird.

---

## 1. Vom Zeitsignal zum Spektrum: DFT & STFT

Ein digitales Audiosignal $x[n]$ zeigt lediglich die Amplitude (Lautstärke) über die Zeit. Um zu erkennen, **welche Töne** erklingen, müssen wir wissen, welche **Frequenzen** im Signal stecken.

### Die Diskrete Fourier-Transformation (DFT / FFT)
Die **Fast Fourier Transform (FFT)** zerlegt ein Signal der Länge $N$ in $N$ komplexe Frequenzanteile (Bins):

$$X[k] = \sum_{n=0}^{N-1} x[n] \cdot e^{-i \frac{2\pi}{N} k n}$$

Der Frequenzabstand zwischen zwei Bins beträgt:

$$\Delta f = \frac{f_s}{N_{\text{FFT}}}$$

* **Warum `n_fft = 8192` bei $f_s = 44.100\text{ Hz}$?**
  * Bei `n_fft = 4096` ist $\Delta f \approx 10.77\text{ Hz}$. Im tieferen Tonbereich (z. B. $F_3 = 174.61\text{ Hz}$ vs. $F\sharp_3 = 185.00\text{ Hz}$) liegen zwei Halbtöne nur $10.39\text{ Hz}$ auseinander – sie würden in denselben Bin verschmieren.
  * Mit `n_fft = 8192` halbiert sich der Abstand auf $\Delta f \approx 5.38\text{ Hz}$, sodass benachbarte Halbtöne sauber getrennt werden.

### Die Short-Time Fourier Transform (STFT)
Musik verändert sich über die Zeit (Akkordwechsel, Melodien). Statt einer einzigen FFT über das gesamte Stück schiebt die **STFT** ein kurzes Fenster (z. B. Hann-Window der Länge $N_{\text{FFT}}$) in Schritten von `hop_length` Samples über das Signal und berechnet jeweils eine lokale FFT:

```mermaid
flowchart LR
    A["1D PCM Zeitsignal\n(Länge N)"] -->|"Fensterung (n_fft=8192)\nSchrittweite (hop=2048)"| B["STFT Spektrogramm\n(Frequenzbins x Zeitframes)"]
    B -->|"Logarithmische Abbildung\n& Oktav-Faltung"| C["Chromagramm\n(12 Tonklassen x Zeitframes)"]
    C -->|"Mittelwert über Zeit +\nZentrierung & Normierung"| D["12D Chroma-Vektor\n(C .. B)"]
    D -->|"Matrix-Produkt gegen\n24 Key-Profile"| E["Beste Tonart + Konfidenz\n(z. B. C Major, 0.70)"]
```

---

## 2. Logarithmische Tonhöhen & Chromagramm (12 Tonklassen)

Das menschliche Gehör nimmt Tonhöhen **logarithmisch** wahr: Eine Verdopplung der Frequenz entspricht exakt einer **Oktave** (z. B. $A_3 = 220\text{ Hz}$, $A_4 = 440\text{ Hz}$, $A_5 = 880\text{ Hz}$).

Die gleichstufige Stimmung unterteilt jede Oktave in **12 Halbtöne** (*Pitch Classes*):

$$\text{C}, \text{C}\sharp, \text{D}, \text{D}\sharp, \text{E}, \text{F}, \text{F}\sharp, \text{G}, \text{G}\sharp, \text{A}, \text{A}\sharp, \text{B}$$

Ein **Chromagramm** faltet alle Oktaven zusammen („Oktaväquivalenz“): Die Energie aller $C$-Töne ($C_2, C_3, C_4, C_5, \dots$) wird im Bin `0` (`C`) aufsummiert, alle $C\sharp$-Töne in Bin `1`, usw. Das Ergebnis pro Zeitframe ist ein kompakter **12-dimensionaler Vektor**.

### Warum `octwidth=None` in `chroma_stft`?
Standardmäßig legt `librosa.feature.chroma_stft` eine Gauß-Glockenkurve um $C_5 \approx 523\text{ Hz}$ (`ctroct=5.0, octwidth=2.0`) über die Frequenzen. Dadurch werden tiefere Akkord-Grundtöne (z. B. $C_4 = 261.63\text{ Hz}$ oder $F_3 = 174.61\text{ Hz}$) schwächer gewichtet als die darüberliegende Terz oder Quinte ($E_4, G_4$). Bei reinen Dreiklängen kann das dazu führen, dass fälschlicherweise die parallele Mediante (z. B. *E-Moll* statt *C-Dur*) gewinnt. Mit `octwidth=None` erhalten alle Oktaven gleiches Gewicht.

---

## 3. Tonalitätsprofile: Krumhansl-Schmuckler vs. Temperley

Um aus einem 12D-Chroma-Vektor auf die Tonart zu schließen, vergleicht man ihn mit empirischen Tonart-Profilen für Dur (*Major*) und Moll (*Minor*):

- **Krumhansl-Schmuckler (1982/1990):** Basiert auf psychoakustischen Hörtests (*Probe-Tone-Methode*). Der Grundton hat das höchste Gewicht ($6.35$ / $6.33$), gefolgt von Quinte und Terz.
- **Temperley (1999):** Optimiert für polyphone Musik und Akkordfolgen. Im Vergleich zu Krumhansl-Schmuckler gewichtet Temperley die kleine Sexte in Moll moderater ($3.5$ statt $3.98$), wodurch Dur-Dreiklänge (z. B. $F$-Dur) deutlich klarer von ihrem Mediant-Moll ($A$-Moll) getrennt werden.

Durch zyklisches Verschieben (*Rotation*) des Grundprofils um $0 \dots 11$ Halbtöne entstehen exakt **24 Referenzprofile** (12 Dur- und 12 Moll-Tonarten).

---

## 4. Zentrierte Kosinus-Ähnlichkeit (Pearson-Korrelation)

Vergleicht man zwei rein positive Vektoren $\vec{a}, \vec{b} \ge 0$ direkt über die einfache Kosinus-Ähnlichkeit, liegen fast alle Ergebnisse zwischen $0.7$ und $0.98$ – selbst bei gleichverteiltem Rauschen.

Deshalb **zentrieren** wir beide Vektoren zuerst um ihren Mittelwert ($\tilde{a} = \vec{a} - \bar{a}$) und normieren auf die euklidische Länge $1$:

$$r(\vec{a}, \vec{b}) = \frac{\tilde{a} \cdot \tilde{b}}{\|\tilde{a}\|_2 \, \|\tilde{b}\|_2} \in [-1.0, +1.0]$$

Dies entspricht exakt dem **Pearson-Korrelationskoeffizienten**:
- Werte nahe $+1.0$ bedeuten, dass genau die erwarteten Tonklassen stark und tonartfremde Töne schwach ausgeprägt sind.
- Gleichverteiltes Rauschen fällt auf $\approx 0.0$.
- Den besten Korrelationswert begrenzen wir auf $[0.0, 1.0]$ und geben ihn als `confidence` zurück.

---

## 5. Programmtechnische Code-Analyse (Code Deep Dive)

In [`backend/dsp/key_detector.py`](../../backend/dsp/key_detector.py) setzen wir diese Pipeline hochperformant mit NumPy und Librosa um:

### A. Vorberechnete Profilmatrix statt Laufzeit-Schleifen
```python
def _build_profile_matrix(
    major_profile: np.ndarray,
    minor_profile: np.ndarray,
) -> tuple[np.ndarray, tuple[tuple[str, str], ...]]:
    rows: list[np.ndarray] = []
    labels: list[tuple[str, str]] = []

    for mode_name, base_profile in (("Major", major_profile), ("Minor", minor_profile)):
        for shift, tonic in enumerate(PITCH_CLASSES):
            rotated = np.roll(base_profile, shift)
            rows.append(_center_and_l2_normalize(rotated))
            labels.append((tonic, mode_name))

    return np.vstack(rows), tuple(labels)
```
* **`np.roll(base_profile, shift)`:** Verschiebt die Elemente des 12er-Arrays zyklisch nach rechts. Bei `shift = 9` (`"A"`) wandert der Grundton von Index `0` (`C`) exakt auf Index `9` (`A`), die kleine Terz von `3` auf `(3 + 9) % 12 = 0` (`C`), usw.
* **`np.vstack(rows)`:** Stapelt die 24 normierten Zeilenvektoren zu einer einzigen zusammenhängenden `(24, 12)`-Float32-Matrix. Diese wird beim Modul-Import **einmalig** berechnet.

### B. Alle 24 Korrelationen in einem einzigen Matrix-Vektor-Produkt (`@`)
```python
correlations = profile_matrix @ normalized_chroma_vec
best_index = int(np.argmax(correlations))
```
* Weil jede Zeile von `profile_matrix` und auch `normalized_chroma_vec` bereits zentriert und auf Länge $1$ normiert sind, reduziert sich die gesamte Kosinus-Ähnlichkeit für alle 24 Tonarten auf ein einziges Matrix-Vektor-Produkt (`@`-Operator in Python / BLAS-Routine in C).
* `np.argmax(correlations)` liefert den Index der Tonart mit der höchsten Korrelation.

### C. Dynamische `n_fft`-Anpassung für kurze Audio-Chunks
```python
effective_n_fft = min(n_fft, samples_f32.size)
effective_hop = max(1, min(hop_length, effective_n_fft // 4))
```
* Erhält `detect_key` ein sehr kurzes Audioschnipsel (z. B. $0.2\text{ s}$ bei $16\text{ kHz} = 3200\text{ Samples} < 8192$), wird `n_fft` automatisch auf die verfügbare Sample-Länge begrenzt. So entstehen weder unnötiges Zero-Padding noch Librosa-Warnungen.

### D. Unveränderliches Ergebnisobjekt (`@dataclass(frozen=True)`)
```python
@dataclass(frozen=True)
class KeyResult:
    key: str
    tonic: str
    mode: str
    confidence: float
    chroma: tuple[float, ...]
```
* `frozen=True` macht das Ergebnisobjekt nach der Erzeugung unveränderlich (immutable) und schützt davor, Analysewerte im weiteren Verlauf versehentlich zu überschreiben.
* `chroma` wird als `tuple[float, ...]` statt als `list` gespeichert, damit das gesamte Objekt konsistent unveränderlich bleibt.
