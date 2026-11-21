# Konzept 07: Offscreen Documents, Tab-Audio-Capture & Web Audio Passthrough

Dieses Dokument erklärt die Architektur und die programmtechnischen Details von **Etappe 2.2**: Warum eine Manifest-V3-Erweiterung für Web Audio ein verstecktes **Offscreen Document** benötigt, wie die kurzlebige `streamId` über `chrome.tabCapture` sicher beschafft wird und warum der **Audio-Passthrough (`AudioDestinationNode`)** beim Tab-Capture zwingend erforderlich ist.

---

## 1. Theoretische & architektonische Grundlagen

### Warum weder Service Worker noch Popup den `AudioContext` halten können
In Manifest V3 existieren drei getrennte Browser-Kontexte mit unterschiedlichen Lebenszyklen und Fähigkeiten:

| Kontext | DOM & Web Audio API (`AudioContext`)? | Lebensdauer | Aufgabe in Chromaflow |
| :--- | :--- | :--- | :--- |
| **Popup (`popup.html`)** | Ja | Nur solange das Popup sichtbar ist | Startet per Nutzer-Klick (`getMediaStreamId`), zeigt Status & Steuerung |
| **Service Worker (`background.js`)** | Nein (reiner Worker-Thread) | Ephemer (schläft nach ca. 30s Inaktivität ein) | Koordiniert Healthcheck, Offscreen-Lebenszyklus, Tabs & Toolbar-Badge |
| **Offscreen Document (`offscreen.html`)** | Ja (unsichtbare HTML-Seite) | Bleibt aktiv, solange der Audio-Graph läuft | Empfängt den Tab-Stream via `getUserMedia` und betreibt den Web-Audio-Graphen |

### `Reason.USER_MEDIA` und das User-Gesture-Fenster
1. **Warum `Reason.USER_MEDIA` statt `AUDIO_PLAYBACK`?**
   Chromium verlangt bei `chrome.offscreen.createDocument(...)` einen expliziten Grund (`reasons`). `AUDIO_PLAYBACK` schließt das Offscreen-Dokument automatisch nach **30 Sekunden Stille** – etwa in einer Pause zwischen zwei Songs. `USER_MEDIA` ist genau für Streams aus `navigator.mediaDevices.getUserMedia(...)` gedacht und hält das Dokument stabil offen, bis der Capture explizit beendet wird oder der Tab schließt.
2. **Synchrones User-Gesture-Fenster bei `chrome.tabCapture.getMediaStreamId()`:**
   Die `tabCapture`-API ist an eine direkte Nutzerinteraktion gebunden (`activeTab`-Prinzip). Ruft das Popup vor `chrome.tabCapture.getMediaStreamId(...)` ein `await` auf (z. B. erst eine Nachricht an den Service Worker), gilt die Klick-Geste oft als abgelaufen (`"Extension has not been invoked for the current page"`). Deshalb wird `activeTabId` vorab beim Öffnen des Popups ermittelt und `getMediaStreamId()` im Klick-Handler **sofort synchron** angestoßen.

### Warum `AudioDestinationNode` (Passthrough) Pflicht ist
Sobald Chromium das Audio eines Tabs über `chrome.tabCapture` abgreift, leitet der Browser den Ton **exklusiv** in den `MediaStream` der Extension um — der Tab selbst wird für den Nutzer stummgeschaltet. Erst wenn der Web-Audio-Graph im Offscreen-Dokument den `MediaStreamAudioSourceNode` aktiv mit `audioContext.destination` (dem `AudioDestinationNode` der Systemausgabe) verbindet, bleibt die Musik für den Nutzer hörbar. Gleichzeitig kann ein paralleler Zweig (`AnalyserNode`, ab Etappe 2.3 der PCM-Sampler) verlustfrei mitlauschen.

```mermaid
flowchart LR
    subgraph BrowserTab ["Browser-Tab (YouTube / SoundCloud)"]
        AudioOut["Tab-Audioausgabe (durch tabCapture umgeleitet)"]
    end

    subgraph Popup ["Popup UI (popup.js)"]
        Click["Klick: Tab-Audio starten"]
        StreamId["chrome.tabCapture.getMediaStreamId()"]
    end

    subgraph SW ["Service Worker (background.js)"]
        Lifecycle["Offscreen-Lock & State-Persistenz"]
    end

    subgraph Offscreen ["Offscreen Document (offscreen.html / audio_graph.js)"]
        GUM["getUserMedia (chromeMediaSource: tab)"]
        Source["MediaStreamAudioSourceNode"]
        Dest["AudioDestinationNode (Passthrough -> Lautsprecher)"]
        Tap["AnalyserNode (Signal-Check / ab 2.3: PCM-Sampler)"]
    end

    Click -->|"Synchron in User-Gesture"| StreamId
    StreamId -->|"streamId per sendMessage"| Lifecycle
    Lifecycle -->|"createDocument (USER_MEDIA)"| GUM
    AudioOut -.->|"Tab-Stream"| GUM
    GUM --> Source
    Source -->|"Hörbarer Passthrough"| Dest
    Source -.->|"Paralleler Abgriff"| Tap
```

### Lebenszyklus, Fehler-Rollback & State-Reconciliation
Da der Service Worker einschlafen oder der Nutzer den erfassten Tab direkt über das Tab-`X` schließen kann, müssen Start, Stopp und unerwartete Abbrüche konsistent synchronisiert werden:

```mermaid
sequenceDiagram
    participant Popup as "Popup (popup.js)"
    participant SW as "Service Worker (background.js)"
    participant Offscreen as "Offscreen (offscreen.js)"
    participant Store as "chrome.storage.local"

    Popup->>Popup: "Klick -> getMediaStreamId() synchron"
    Popup->>SW: "START_CAPTURE (streamId, tabId)"
    SW->>Store: "captureState = starting"
    SW->>Offscreen: "ensureOffscreenDocument() + OFFSCREEN_START_CAPTURE"
    Offscreen->>Offscreen: "getUserMedia() + createCaptureAudioGraph()"
    alt "Erfolg"
        Offscreen-->>SW: "{ok: true, sampleRate, channelCount, passthroughActive}"
        SW->>Store: "captureState = capturing"
        SW->>SW: "Toolbar-Badge = LIVE"
    else "Fehler (z. B. ungültige streamId)"
        Offscreen-->>SW: "{ok: false, error}"
        SW->>Offscreen: "closeOffscreenDocumentIfOpen() (Rollback)"
        SW->>Store: "captureState = error"
    end

    Note over SW,Offscreen: "Beim Tab-Schließen oder Aufwachen"
    SW->>Offscreen: "GET_CAPTURE_STATE -> OFFSCREEN_GET_STATUS"
    Offscreen-->>SW: "Kein Dokument / nicht aktiv"
    SW->>Store: "Reconcile -> captureState = idle (Badge zurück auf OK/OFF)"
```

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### A. Concurrency-Lock für das einzelne Offscreen-Dokument ([background.js](../../extension/background.js))
```javascript
let creatingOffscreenPromise = null;

async function ensureOffscreenDocument() {
  if (await hasOffscreenDocument()) {
    return;
  }

  if (creatingOffscreenPromise) {
    await creatingOffscreenPromise;
    return;
  }

  const reason = chrome.offscreen?.Reason?.USER_MEDIA ?? "USER_MEDIA";
  creatingOffscreenPromise = chrome.offscreen.createDocument({
    url: OFFSCREEN_DOCUMENT_PATH,
    reasons: [reason],
    justification:
      "Tab-Audio via Web Audio API im Offscreen Document empfangen und hörbar durchschleifen.",
  });

  try {
    await creatingOffscreenPromise;
  } finally {
    creatingOffscreenPromise = null;
  }
}
```
* **Einzel-Dokument-Garantie:** Chromium erlaubt maximal ein Offscreen-Dokument pro Profil und wirft bei parallelem `createDocument()` einen Fehler. Indem `creatingOffscreenPromise` synchron vor dem `await` gesetzt und erst im `finally`-Block auf `null` zurückgesetzt wird, warten konkurrierende Aufrufe einfach auf dieselbe Initialisierung.
* **`chrome.runtime.getContexts(...)`:** Prüft direkt gegen die Extension-URL des Offscreen-Dokuments (`chrome.runtime.getURL(OFFSCREEN_DOCUMENT_PATH)`), statt auf eine flüchtige globale Boolean-Variable zu vertrauen, die beim Schlafen des Service Workers verloren ginge.

### B. Web-Audio-Passthrough, `AnalyserNode` und idempotentes `dispose()` ([audio_graph.js](../../extension/offscreen/audio_graph.js))
```javascript
if (audioContext.state === "suspended") {
  await audioContext.resume();
}

sourceNode = audioContext.createMediaStreamSource(mediaStream);
sourceNode.connect(audioContext.destination);

analyserNode = audioContext.createAnalyser();
analyserNode.fftSize = fftSize;
sourceNode.connect(analyserNode);
```
* **Autoplay-Resilienz (`audioContext.resume()`):** Auch in einem unsichtbaren Offscreen-Dokument kann ein neu erstellter `AudioContext` zunächst im Zustand `"suspended"` starten; `await audioContext.resume()` aktiviert die Audio-Verarbeitung zuverlässig.
* **Vorbelegter `Float32Array`-Puffer in `measureRms()`:** Statt bei jedem Messzyklus ein neues Typ-Array zu allozieren, nutzt `measureRms()` einen einmalig erzeugten `Float32Array(analyserNode.fftSize)`-Puffer und berechnet den Effektivwert $\text{RMS} = \sqrt{\frac{1}{N}\sum x_i^2}$ direkt über `analyserNode.getFloatTimeDomainData(...)`.
* **Idempotentes `dispose()` ohne Falsch-Alarme:** Beim regulären Beenden setzt `dispose()` zuerst `disposed = true`, entfernt die `"ended"`-Event-Listener von allen Tracks, stoppt alle `MediaStreamTrack`s, trennt die Audio-Knoten (`disconnect()`) und schließt den `AudioContext` (`audioContext.close()`). Dadurch löst ein gewolltes Stoppen niemals versehentlich den `onTrackEnded`-Callback für unerwartete Abbrüche aus.

### C. Zielgerichtetes Messaging & Promise-Queue im Offscreen-Worker ([offscreen.js](../../extension/offscreen.js))
```javascript
let operationQueue = Promise.resolve();

function enqueue(task) {
  const nextOperation = operationQueue.then(task, task);
  operationQueue = nextOperation.catch(() => {});
  return nextOperation;
}
```
* **Serialisierung ohne Queue-Blockade:** Schnelle Doppelklicks auf Start/Stop werden über `operationQueue` strikt nacheinander abgearbeitet. Der Trick `operationQueue = nextOperation.catch(() => {})` verhindert, dass eine fehlgeschlagene Operation die gesamte nachfolgende Kette in den `rejected`-Zustand reißt.
* **Target-Routing (`message?.target !== MSG_TARGETS.OFFSCREEN`):** Da `chrome.runtime.sendMessage` in einer Extension sowohl vom Service Worker als auch vom Offscreen-Dokument empfangen werden kann, ignoriert jeder Listener fremde Ziele sofort synchron mit `return false`. Erst bei passendem Ziel und asynchroner Antwort liefert der (bewusst **nicht** `async` deklarierte) Listener exakt `return true`.

### D. Synchroner User-Gesture-Start & reaktives UI ([popup.js](../../extension/popup.js))
```javascript
function handleCaptureToggleClick() {
  if (currentCaptureState === CAPTURE_STATES.CAPTURING) {
    void runStopCapture();
    return;
  }

  // Call getMediaStreamId synchronously inside the click event so the user gesture stays valid.
  const streamIdPromise = requestTabStreamId(activeTabId);
  void runStartCapture(streamIdPromise, activeTabId);
}
```
* **Kein `async` am Click-Handler-Einstieg:** `requestTabStreamId(activeTabId)` ruft `chrome.tabCapture.getMediaStreamId(...)` sofort synchron im Event-Handler auf und verpackt erst den Callback in ein `Promise`.
* **Security by Design:** Die erhaltene `streamId` fließt ausschließlich flüchtig über `chrome.runtime.sendMessage` ins Offscreen-Dokument und wird niemals in `chrome.storage.local` gespeichert; das Popup rendert sämtliche Statuswerte, Fehlertexte und Sample-Raten ausschließlich über `textContent` und `dataset`.
