# Konzept 02: Digitale Audio-Grundlagen & PCM (Pulse Code Modulation)

Dieses Dokument erklärt die physikalischen und mathematischen Grundlagen, wie analoger Schall im Computer digitalisiert, gespeichert und verarbeitet wird. Es bildet das theoretische Fundament für die Audio-Ingestion in Chromaflow.

---

## 1. Vom analogen Schall zur digitalen Repräsentation

Akustischer Schall ist eine kontinuierliche Druckschwankung der Luft (mechanische Welle). Ein Mikrofon wandelt diese Druckschwankungen in eine analoge elektrische Spannung um. 

Ein Computer kann jedoch keine kontinuierlichen Signale speichern. Er muss das Signal in zwei Dimensionen diskretisieren:
1. **Zeitachse $\rightarrow$ Sampling (Abtastung)**
2. **Amplitudenachse $\rightarrow$ Quantisierung (Bittiefe)**

Dieses Standardverfahren zur Repräsentation unkomprimierter Audiodaten heißt **PCM (Pulse Code Modulation)**.

```mermaid
flowchart LR
    A["Kontinuierliche Druckwelle\n(Analoges Schallsignal)"] -->|"Mikrofon / TabCapture"| B["Elektrische Spannung"]
    B -->|"Sampling\n(z. B. 44.100 x pro Sekunde)"| C["Zeitdiskrete Abtastwerte"]
    C -->|"Quantisierung\n(z. B. 16-Bit Int oder 32-Bit Float)"| D["PCM-Audiopuffer\n(NumPy Array / Bytes)"]
```

---

## 2. Das Sampling-Theorem (Nyquist-Shannon)

Die **Samplingrate (Abtastrate $f_s$)** gibt an, wie viele Messwerte (Samples) pro Sekunde aufgezeichnet werden.

### Die mathematische Regel:
Um ein Signal mit einer Maximalfrequenz $f_{\text{max}}$ ohne Informationsverlust digital rekonstruieren zu können, muss die Samplingrate mehr als doppelt so hoch sein wie die höchste vorkommende Frequenz:

$$f_s > 2 \cdot f_{\text{max}}$$

Wird dieses Kriterium verletzt, kommt es zu sogenanntem **Aliasing** (Spiegelfrequenzen): Hohe Töne werden fälschlicherweise als tiefe Scheintöne interpretiert.

### Warum 44.100 Hz (44.1 kHz)?
- Das menschliche Gehör nimmt Frequenzen bis maximal ca. $20.000\text{ Hz}$ wahr.
- Nach Nyquist-Shannon ist eine Mindestrate von $2 \times 20.000\text{ Hz} = 40.000\text{ Hz}$ nötig.
- Die Audio-CD-Norm wählte $44.100\text{ Hz}$, um einen Puffer für analoge Tiefpassfilter (Anti-Aliasing-Filter) zu schaffen.
- Moderne Web Audio APIs arbeiten typischerweise mit $44.1\text{ kHz}$ oder $48\text{ kHz}$.

---

## 3. Quantisierung & Wertebereiche (Bittiefe)

Die Quantisierung bestimmt, wie fein die Lautstärke (Amplitude) jedes einzelnen Samples aufgelöst wird.

| Format | Wertebereich | Dynamikumfang | Typischer Einsatzzweck |
| :--- | :--- | :--- | :--- |
| **16-Bit Integer (Int16)** | $-32.768$ bis $+32.767$ | $\approx 96\text{ dB}$ | CD-Audio, WAV-Dateien, Endkunden-Distribution |
| **32-Bit Float (Float32)** | $-1.0$ bis $+1.0$ | $> 1500\text{ dB}$ (praktisch unbegrenzt) | Web Audio API, DSP-Berechnungen, Librosa, NumPy |

### Warum Float32 im Backend & Web Audio?
- **Kein Clipping bei Zwischenrechnungen:** In 16-Bit führt ein Wert $> 32767$ sofort zu harter digitaler Verzerrung (Clipping). In Float32 kann kurzzeitig über $1.0$ gerechnet und später normalisiert werden.
- **Einfache Mathematik:** Ein Amplitudenwert von $0.0$ bedeutet absolute Stille, $+1.0$ ist Vollaussteuerung (0 dBFS).

### Konvertierung Int16 $\leftrightarrow$ Float32:
Um ein 16-Bit Sample $x_{\text{int}}$ in ein normalisiertes Float-Sample $x_{\text{float}}$ zu überführen:

$$x_{\text{float}} = \frac{x_{\text{int}}}{32768.0}$$

---

## 4. Kanal-Organisation: Mono vs. Stereo

Im Browser liegt Audio meist als **Stereo (2 Kanäle: Links & Rechts)** vor. Im Speicher werden die Samples meist **interleaved** (verschachtelt) abgelegt:

```
Index:    0      1      2      3      4      5
Sample: [ L_0 ][ R_0 ][ L_1 ][ R_1 ][ L_2 ][ R_2 ] ...
```

### Downmix auf Mono für Musik-Analyse:
Für die Erkennung von BPM und Tonart (Key) wird in der Regel kein Stereopanorama benötigt; beide Kanäle tragen dieselbe harmonische und rhythmische Information.

Wir mitteln daher die Stereokanäle zu einem einzigen Monosignal:

$$s_{\text{mono}}[n] = \frac{L[n] + R[n]}{2}$$

Dies halbiert die Datenmenge und beschleunigt Fourier-Transformationen und Autokorrelationen um 50%.

---

## 5. Das WAV/RIFF-Dateiformat

WAV ist ein Containerformat basierend auf der **RIFF (Resource Interchange File Format)**-Struktur. Es besteht aus aufeinanderfolgenden "Chunks":

```
 0               4               8              12
+---------------+---------------+---------------+
|  "RIFF"       |  File-Größe   |  "WAVE"       |
+---------------+---------------+---------------+
|  "fmt "       |  Chunk-Größe  | Audio-Format  |
| (16 bytes)    |  (z.B. 16)    | 1 = PCM       |
+---------------+---------------+---------------+
| Num Channels  |  Sample Rate  |  Byte Rate    |
| (1=Mono,2=St) |  (z.B. 44100) | (Samplerate * BlockAlign)
+---------------+---------------+---------------+
|  Block Align  | Bits/Sample   |  "data"       |
| (Channels*BPS)| (z.B. 16)     |               |
+---------------+---------------+---------------+
|  Data-Größe   | Audio Samples (PCM Raw Bytes) |
|  (N Bytes)    | ...                           |
+---------------+---------------+---------------+
```

Durch das Auslesen dieser Chunks erfährt unser Backend exakt:
- Wie viele Samples vorliegen ($N / (\text{Kanäle} \times \text{BytesPerSample})$).
- Wie lang das Audioschnipsel in Sekunden ist: $\text{Dauer} = \frac{\text{Anzahl Samples}}{\text{Sample Rate}}$.

---

## 6. Mathematische Synthese von Test-Tönen

Um Tests ohne externe MP3/WAV-Dateien durchzuführen, synthetisieren wir Test-Signale mathematisch über trigonometrische Funktionen.

### Sinus-Schwingung (Reiner Einzelton):
Ein reiner Ton mit Frequenz $f$ (z. B. Kammerton A = $440\text{ Hz}$) und Amplitude $A \in [0.0, 1.0]$ bei einer Abtastrate $f_s$:

$$s[n] = A \cdot \sin\left(2\pi \cdot f \cdot \frac{n}{f_s}\right), \quad n = 0, 1, \dots, N-1$$

### Akkorde (Überlagerung mehrerer Frequenzen):
Ein Akkord entsteht durch lineare Superposition (Addition) mehrerer Frequenzen. Beispiel: C-Dur Dreiklang ($C_4 \approx 261.63\text{ Hz}$, $E_4 \approx 329.63\text{ Hz}$, $G_4 \approx 392.00\text{ Hz}$):

$$s_{\text{chord}}[n] = \frac{1}{3} \left( \sin(2\pi f_C t_n) + \sin(2\pi f_E t_n) + \sin(2\pi f_G t_n) \right)$$

Der Vorfaktor $\frac{1}{3}$ verhindert, dass die Summe $1.0$ übersteigt und Verzerrungen entstehen.
