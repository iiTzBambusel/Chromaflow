# Konzept 01: Networking, ASGI & CORS

Dieses Dokument erklärt die zentralen architektonischen und netzwerktechnischen Grundlagen, die für das Zusammenspiel zwischen dem lokalen Python-Backend und der Browser-Erweiterung unter WSL2 entscheidend sind.

---

## 1. Webserver-Architekturen: WSGI vs. ASGI

In der Python-Webentwicklung ist ein Gateway-Interface das Bindeglied zwischen dem Webserver (der TCP-Sockets und HTTP-Pakete verwaltet) und dem eigentlichen Python-Code (der Endpunkte und Logik definiert).

```mermaid
flowchart TD
    subgraph WSGI ["Klassisches WSGI (z. B. Flask / Django)"]
        direction TB
        R1["Request 1"] --> T1["Thread 1 (blockiert)"]
        R2["Request 2"] --> T2["Thread 2 (blockiert)"]
        R3["Request 3"] --> Q["Warteschlange (Pool erschöpft)"]
    end

    subgraph ASGI ["Modernes ASGI (z. B. FastAPI + Uvicorn)"]
        direction TB
        AR1["Audio Chunk 1"] --> EV["Asynchrone Event-Loop\n(Einzelner Thread / uvloop)"]
        AR2["Audio Chunk 2"] --> EV
        AR3["Health Check"] --> EV
        EV --> Task1["async Task 1"]
        EV --> Task2["async Task 2"]
        EV --> Task3["async Task 3"]
    end
```

### WSGI (Web Server Gateway Interface – PEP 3333)
* **Funktionsweise:** Jeder eingehende HTTP-Request wird einem synchronen Thread oder Prozess zugewiesen.
* **Problem bei Audio/Streaming:** Wenn ein Request Zeit benötigt (z. B. Berechnung einer FFT oder Empfang eines großen Audio-Chunks), blockiert dieser Thread vollständig. Werden 10 Chunks gleichzeitig gesendet, sind 10 Threads blockiert. Für Echtzeitanwendungen, WebSockets oder hochfrequente Stream-Updates ist WSGI ungeeignet.

### ASGI (Asynchronous Server Gateway Interface)
* **Funktionsweise:** Basiert auf Pythons `asyncio`-Event-Loop. Ein einzelner Prozess kann tausende Verbindungen nebenläufig verwalten. Während ein Task auf I/O wartet (z. B. Netzwerk-Datenpaket oder Audio-Puffer), wechselt die Event-Loop sofort zum nächsten Task.
* **Uvicorn:** Ein extrem schneller ASGI-Webserver, der auf `uvloop` (C-basiertes libuv) und `httptools` aufbaut.
* **FastAPI:** Baut auf dem ASGI-Toolkit **Starlette** und der Validierungsbibliothek **Pydantic** auf. Endpunkte können als `async def` deklariert werden.

---

## 2. WSL2-Netzwerkarchitektur: `0.0.0.0` vs. `127.0.0.1`

WSL2 (Windows Subsystem for Linux 2) läuft als leichtgewichtige virtuelle Hyper-V-Maschine mit eigenem Linux-Kernel und eigener virtueller Netzwerkkarte (vEthernet).

```mermaid
flowchart LR
    subgraph Windows ["Windows Host System"]
        Browser["Brave Browser\n(Ruft http://localhost:8000 auf)"]
    end

    subgraph WSL2 ["WSL2 Linux VM (Ubuntu)"]
        vEth["Virtuelle Schnittstelle (eth0: 172.x.x.x)"]
        Loopback["WSL Loopback (lo: 127.0.0.1)"]
        Uvicorn["Uvicorn Server"]

        vEth --> Uvicorn
        Loopback --> Uvicorn
    end

    Browser -->|"WSL2 localhost-Forwarding"| vEth
```

### Der Unterschied der Bind-Adressen:
1. **`127.0.0.1` (Localhost / Loopback):**
   - Bindet der Server an `127.0.0.1`, lauscht er **ausschließlich** auf Pakete, die *innerhalb* der WSL2-Linux-Umgebung selbst erzeugt werden.
   - Pakete, die von außen über die virtuelle Netzwerkschnittstelle (`eth0`) eintreffen, werden vom Kernel abgewiesen.
2. **`0.0.0.0` (Inaddr Any / Wildcard):**
   - Weist das Betriebssystem an, auf **allen vorhandenen Netzwerk-Interfaces** auf Port 8000 zu lauschen (sowohl `lo` als auch `eth0`).
   - Windows 11 / WSL2 spiegelt `localhost` in die VM. Damit dieser Verbindungsaufbau aus Windows gelingt, muss Uvicorn an `0.0.0.0` gebunden sein.

---

## 3. CORS (Cross-Origin Resource Sharing)

### Same-Origin Policy (SOP)
Browser erzwingen standardmäßig die *Same-Origin Policy*. Eine Website oder App auf `Origin A` darf keine Daten von `Origin B` lesen, es sei denn, `Origin B` erlaubt dies explizit über HTTP-Header.

Eine Origin definiert sich aus:
$$\text{Schema} + \text{Domain} + \text{Port}$$

### Die Situation bei Browser-Erweiterungen:
* Das Backend läuft auf `http://localhost:8000`.
* Das Offscreen-Dokument bzw. das Popup der Chrome-Erweiterung läuft unter einem eigenen Schema:
  `chrome-extension://<erweiterungs-id>/offscreen/offscreen.html`.
* Da Schema (`chrome-extension:` vs `http:`) und Port unterschiedlich sind, betrachtet der Browser jeden Request als **Cross-Origin**.

```mermaid
sequenceDiagram
    autonumber
    participant Ext as Chrome-Erweiterung (chrome-extension://...)
    participant API as FastAPI Backend (http://localhost:8000)

    Note over Ext,API: Preflight Request (OPTIONS)
    Ext->>API: OPTIONS /api/analyze<br/>Origin: chrome-extension://...<br/>Access-Control-Request-Method: POST
    API-->>Ext: HTTP 200 OK<br/>Access-Control-Allow-Origin: *<br/>Access-Control-Allow-Methods: POST, GET, OPTIONS

    Note over Ext,API: Eigentlicher Daten-Request
    Ext->>API: POST /api/analyze (Audio-Daten)
    API-->>Ext: HTTP 200 OK (JSON: {bpm, key})
```

### Lösung in FastAPI:
Wir binden FastAPIs `CORSMiddleware` ein und erlauben alle Origins (`allow_origins=["*"]`) mit Credentials (`allow_credentials=True`):

```python
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

> [!NOTE]
> **Wichtiges CORS-Detail bei `allow_credentials=True`:**
> Laut W3C-Sicherheitsstandard darf ein Server niemals `Access-Control-Allow-Origin: *` zusammen mit `Access-Control-Allow-Credentials: true` senden. FastAPI/Starlette löst dies intelligent: Wenn `allow_origins=["*"]` gesetzt ist, spiegelt die Middleware den genauen Wert des eingehenden `Origin`-Headers (z. B. `chrome-extension://...`) dynamisch in `Access-Control-Allow-Origin` wider und setzt `Access-Control-Allow-Credentials: true`. Dadurch akzeptiert der Browser die Antwort auch mit Credentials.
