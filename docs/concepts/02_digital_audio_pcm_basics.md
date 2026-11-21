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

---

## 7. Programmtechnische Code-Analyse (Code Deep Dive)

In diesem Abschnitt untersuchen wir die programmtechnische Umsetzung in [`backend/synth.py`](../../backend/synth.py), [`backend/audio.py`](../../backend/audio.py) und [`backend/main.py`](../../backend/main.py).

### A. Vektorisierte Tongenerierung in `backend/synth.py`

#### 1. `np.linspace(0, duration_sec, total_samples, endpoint=False)`
* **Was tut es?** Erzeugt ein 1D-Array von `total_samples` gleichmäßig verteilten Zeitpunkten zwischen $0$ und `duration_sec`.
* **Warum `endpoint=False`?** Standardmäßig schließt `np.linspace` den Endwert ein (`endpoint=True`). Bei Audiosignalen und Fourier-Analysen führt das Einschließen des Endpunkts jedoch dazu, dass der allerletzte Abtastwert mit dem Startwert der nächsten Periode identisch ist. Das erzeugt einen minimalen Phasensprung (Glitches / Klicks) bei Aneinanderreihung. Mit `endpoint=False` wird das Intervall $[0, T)$ mathematisch exakt in äquidistante Zeitschritte $\Delta t = \frac{1}{f_s}$ unterteilt.

#### 2. Vektorisierung statt Python-Schleife
```python
signal = amplitude * np.sin(2.0 * np.pi * frequency_hz * t, dtype=np.float32)
```
* Würde man eine normale Python-`for`-Schleife über $44.100$ Samples schreiben, müsste der Python-Interpreter für jedes einzelne Sample Typ-Checks, Boxing/Unboxing und Funktionsaufrufe durchführen (dauert ca. 15–30 ms in reinem Python).
* **NumPy-Vektorisierung:** Der Ausdruck `2.0 * np.pi * frequency_hz * t` wird als zusammenhängender C-Array-Puffer im Arbeitsspeicher berechnet. NumPy führt die Sinus-Berechnung mit kompilierter C-Geschwindigkeit und SIMD-Prozessorinstruktionen (AVX2/SSE) parallelisiert aus (dauert unter 0.2 ms).

#### 3. Digitale Skalierung & Clipping
```python
clipped = np.clip(audio, -1.0, 1.0)
int16_samples = (clipped * 32767.0).astype(np.int16)
```
* `np.clip`: Verhindert Integer-Overflows. Wenn ein Float-Wert z. B. $+1.02$ betrüge, würde ein ungeschützter Cast zu `np.int16` überlaufen und zu einem negativen Wert ($-32768$) umschlagen (digitales Knacken).
* Skalierungsfaktor `32767.0`: Ein vorzeichenbehafteter 16-Bit-Integer (`int16`) hat den Bereich $[-32768, +32767]$. Die Multiplikation bildet den Bereich $[-1.0, 1.0]$ exakt auf den maximalen Aussteuerungsbereich ab.

#### 4. Interleaving mit `np.column_stack`
```python
if num_channels == 2 and int16_samples.ndim == 1:
    stereo_samples = np.column_stack((int16_samples, int16_samples))
    raw_pcm = stereo_samples.tobytes()
```
* `np.column_stack`: Nimmt zwei 1D-Arrays der Länge $N$ (linker und rechter Kanal) und stapelt sie nebeneinander zu einer $N \times 2$-Matrix.
* `.tobytes()`: Liest den C-Puffer zeilenweise aus (`Row-Major C-Order`). Dadurch liegen die Bytes im RAM automatisch im interleaved Standardformat vor: $[L_0, R_0, L_1, R_1, \dots]$.

#### 5. In-Memory WAV-Datei via `io.BytesIO`
```python
buffer = io.BytesIO()
with wave.open(buffer, "wb") as wav_file:
    wav_file.setnchannels(num_channels)
    wav_file.setsampwidth(2)
    wav_file.setframerate(sample_rate)
    wav_file.writeframes(raw_pcm)
return buffer.getvalue()
```
* `io.BytesIO()`: Erstellt ein virtuelles Dateiobjekt komplett im RAM (Heap).
* Pythons Standardmodul `wave` verlangt ein file-like Object mit `.write()`. Durch `BytesIO` schreiben wir eine vollwertige WAV-Datei mit RIFF-Header, ohne die Festplatte zu belasten.
* `buffer.getvalue()`: Gibt die rohen Bytes zurück, die wir direkt per HTTP an APIs senden können.

---

### B. Audio-Ingestion & Parsing in `backend/audio.py`

#### 1. Datencontainer mit `@dataclass`
```python
@dataclass
class AudioData:
    samples: np.ndarray
    sample_rate: int
    duration_sec: float
    channels: int
    num_samples: int
```
* Im Gegensatz zu einem einfachen Python-`dict` erzwingt eine `dataclass` Typdeklarationen und IDE-Autovervollständigung.
* Sie generiert automatisch performante `__init__`, `__repr__` und `__eq__` Methoden ohne Boilerplate.

#### 2. Zero-Copy Bytestream-Parsing via `np.frombuffer`
```python
raw_samples = np.frombuffer(raw_frames, dtype=np.int16)
samples_float = raw_samples.astype(np.float32) / 32768.0
```
* `np.frombuffer`: Interpretiert einen bestehenden Python-`bytes`-Speicherbereich direkt als Array von 16-Bit Zahlen, **ohne** die Daten im RAM zu duplizieren (Zero-Copy View).
* Erst `.astype(np.float32) / 32768.0` allokiert ein neues Array für normalisierte Berechnungen in $[-1.0, 1.0]$.

#### 3. Vektorisierter Stereo-Downmix via `reshape` und `mean`
```python
if channels == 2:
    reshaped = samples_float.reshape(-1, 2)
    mono_samples = reshaped.mean(axis=1)
```
* `samples_float` ist ein flaches 1D-Array der Form $[2N]$.
* `reshape(-1, 2)`: Die Dimension `-1` bedeutet: "Berechne die Zeilenanzahl automatisch so, dass jede Zeile genau 2 Spalten hat ($[N, 2]$)". Jede Zeile repräsentiert nun ein Sample-Paar: `[L_n, R_n]`.
* `.mean(axis=1)`: Berechnet den Mittelwert entlang der horizontalen Achse (Achse 1), also $\frac{L_n + R_n}{2}$ für jede Zeile. Das Ergebnis ist ein 1D-Array der Länge $N$ (reines Mono).

---

### C. Endpunkt-Design in `backend/main.py` (`POST /api/analyze`)

```python
@app.post("/api/analyze")
async def analyze_audio(
    request: Request,
    file: Optional[UploadFile] = File(None),
) -> dict:
```
* **Dualer Payload-Empfang:**
  1. Sendet der Browser ein HTML-Formular oder ein `FormData`-Objekt (`multipart/form-data`), belegt FastAPI den Parameter `file: UploadFile`. Die Bytes werden asynchron gestreamt (`await file.read()`).
  2. Sendet der Browser oder ein CLI-Skript einen direkten Binärstream (`Content-Type: audio/wav`), ist `file` gleich `None`. Der Code greift dann per Fallback auf `raw_bytes = await request.body()` zu.
* **Robuste Fehlerbehandlung mit `HTTPException`:**
  - Scheitert die WAV-Validierung (z. B. Audioschnipsel unter 0.2 Sekunden oder ungültige Samplerate), fängt `except AudioValidationError` dies ab und wirft eine `HTTPException(status_code=400, detail=str(e))`. Der Browser erhält einen sauberen JSON-Fehler und stürzt nicht mit einem unkontrollierten 500 Internal Server Error ab.

