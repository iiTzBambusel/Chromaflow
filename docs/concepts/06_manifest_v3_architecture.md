# Konzept 06: Chromium Manifest V3 Architektur, Service Worker & Security by Design

Dieses Dokument beschreibt die architektonischen, sicherheitstechnischen und programmtechnischen Grundlagen von **Etappe 2.1**: Wie eine moderne Chromium-Erweiterung (Manifest V3) aufgebaut ist, warum der Service Worker kurzlebig (*ephemeral*) arbeitet, wie das Popup mit ihm kommuniziert und wie echte Browser-End-to-End-Tests ohne Node.js/Bundler per Python Playwright funktionieren.

---

## 1. Theoretische & architektonische Grundlagen

### Von Manifest V2 zu Manifest V3: Der ephemere Service Worker
In älteren Chromium-Erweiterungen (Manifest V2) lief häufig eine unsichtbare *Background Page* (ein vollständiger Browser-Tab) dauerhaft im Hintergrund und belegte permanent Arbeitsspeicher, selbst wenn die Extension gar nichts tat.

**Manifest V3 (MV3)** ersetzt diese persistente Seite durch einen **Service Worker (`background.js`)**:
- **Kein DOM, kein `window`, kein `AudioContext`:** Ein Service Worker läuft in einem reinen Worker-Thread. Er kann weder HTML rendern noch Web-Audio-Graphen verarbeiten (deshalb nutzen wir ab Etappe 2.2 zusätzlich `chrome.offscreen`).
- **Event-gesteuerter Lebenszyklus (*Ephemeral*):** Chromium startet den Service Worker nur bei Bedarf (z. B. `onInstalled`, `onStartup`, `onMessage`) und legt ihn nach rund **30 Sekunden Inaktivität** wieder schlafen.
- **Konsequenz für den Zustand:** Globale JavaScript-Variablen im Service Worker gehen beim Einschlafen verloren. Wichtige Zustände (wie der letzte Backend-Health-Status) müssen daher in `chrome.storage.local` persistiert werden.

### Prozess- & Isolationsmodell der Chromaflow-Extension

```mermaid
flowchart LR
    subgraph Browser ["Chromium / Brave (Manifest V3)"]
        direction TB
        Popup["Popup UI (popup.html + popup.js)"]
        SW["Service Worker (background.js)"]
        Storage["chrome.storage.local (Health-Snapshot)"]
        Badge["Toolbar Badge (OK / OFF / ERR)"]
        Offscreen["Offscreen Document (ab Etappe 2.2)"]

        Popup <-->|"chrome.runtime.sendMessage"| SW
        SW <-->|"Persistenz über Idle-Zyklen"| Storage
        SW -->|"chrome.action.setBadge*"| Badge
        SW -.->|"Geplant: Tab-Audio-Pipeline"| Offscreen
    end

    subgraph WSL2 ["WSL2 Backend (FastAPI 0.0.0.0:8000)"]
        Health["GET /health"]
    end

    SW -->|"fetch (3s Timeout, no-store)"| Health
```

### Nachrichtenfluss beim Öffnen des Popups
Ein Popup-Fenster existiert nur exakt so lange, wie es sichtbar ist. Beim Klick außerhalb des Popups wird sein kompletter JS-Kontext sofort zerstört. Deshalb fragt das Popup beim Öffnen zweistufig den Service Worker ab:

```mermaid
sequenceDiagram
    participant User as Nutzer
    participant Popup as Popup (popup.js)
    participant SW as Service Worker (background.js)
    participant Store as chrome.storage.local
    participant API as FastAPI (localhost:8000/health)

    User->>Popup: Klickt auf Toolbar-Icon
    Popup->>SW: sendMessage(GET_HEALTH)
    SW->>Store: get("backendHealth")
    Store-->>SW: Letzter Snapshot (falls vorhanden)
    SW-->>Popup: sendResponse(cachedSnapshot)
    Popup->>Popup: Sofortige Status-Anzeige (ohne Flackern)
    Popup->>SW: sendMessage(CHECK_HEALTH)
    SW->>API: GET /health (AbortController 3000 ms)
    API-->>SW: 200 OK {"status": "ok", "service": "chromaflow-backend"}
    SW->>Store: set("backendHealth", freshSnapshot)
    SW->>SW: chrome.action.setBadgeText("OK")
    SW-->>Popup: sendResponse(freshSnapshot)
    Popup->>Popup: Aktualisiert UI (Verbunden + Latenz in ms)
```

### Security by Design (Stufe 2 der Sicherheits-Checkliste)
1. **Minimale Rechte (`permissions` vs. `host_permissions`):**
   - `permissions` erlaubt nur Chrome-APIs (`tabCapture`, `offscreen`, `storage`).
   - `host_permissions` erlaubt Netzwerkanfragen (`fetch`). Durch die strikte Eingrenzung auf `http://localhost:8000/*` (statt `<all_urls>`) kann die Extension auf keine fremden Webseiten oder Kontodaten zugreifen.
2. **Strikte MV3 Content Security Policy (CSP):**
   - Inline-`<script>`-Blöcke, Inline-Event-Handler (`onclick="..."`), `eval()` und externe CDN-Skripte sind in Manifest V3 blockiert. Alle Skripte werden lokal als ES-Module (`<script type="module" src="popup.js">`) geladen.
3. **XSS-Schutz durch strukturiertes DOM-Rendering:**
   - Werte aus Netzwerkantworten oder Storage werden im Popup niemals über `innerHTML` eingefügt, sondern ausschließlich als reiner Text über `element.textContent = ...` sowie CSS-Zustände über `element.dataset.state = ...`.
4. **WSL2-Netzwerkbrücke & CORS-Vertrag:**
   - Jeder Chromium-Extension wird ein kryptografisch abgeleiteter Origin `chrome-extension://<32-zeichen-id>` (Buchstaben `a`–`p`) zugewiesen. Das FastAPI-Backend in WSL2 erlaubt exakt dieses Muster in seiner CORS-Allowlist ([main.py](../../backend/main.py#L33)) und setzt `Cache-Control: no-store` sowie `X-Content-Type-Options: nosniff`.

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### A. Zero-Build-ES-Module & `Object.freeze()` ([manifest.json](../../extension/manifest.json), [config.js](../../extension/shared/config.js))
```json
"background": {
  "service_worker": "background.js",
  "type": "module"
}
```
* **`"type": "module"`:** Aktiviert natives `import`/`export` direkt im Service Worker – ohne Webpack, Vite oder Node.js. Sowohl `background.js` als auch `popup.js` teilen sich dieselben Konstanten aus [`extension/shared/config.js`](../../extension/shared/config.js).
* **`Object.freeze(...)`:** Friert Lookup-Objekte wie `HEALTH_STATES`, `MSG_TYPES` und `BADGE_STYLE` zur Laufzeit ein, sodass versehentliche Mutationen in anderen Modulen verhindert werden (wichtig: `Object.freeze` wirkt flach, daher werden verschachtelte Objekte in `BADGE_STYLE` explizit einzeln eingefroren).

### B. Der klassische MV3-`onMessage`-Fallstrick ([background.js](../../extension/background.js))
```javascript
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id) {
    return false;
  }

  if (message?.type === MSG_TYPES.CHECK_HEALTH) {
    checkBackendHealth()
      .then(sendResponse)
      .catch((err) =>
        sendResponse(buildHealthSnapshot({ state: HEALTH_STATES.ERROR, error: err?.message }))
      );
    return true;
  }

  return false;
});
```
* **Warum der Listener *nicht* `async` sein darf:** Eine `async`-Funktion gibt in JavaScript immer ein `Promise` zurück. Die Chrome-Messaging-API prüft jedoch strikt auf den **exakten Rückgabewert `true`** (`=== true`), um den Antwortkanal (`sendResponse`) für asynchrone Operationen offen zu halten. Ein `async`-Listener liefert ein `Promise`-Objekt statt `true` – Chromium schließt den Kanal sofort und das Popup erhält `undefined`.
* **Sender-Guard (`sender.id !== chrome.runtime.id`):** Verhindert, dass Nachrichten aus fremden Erweiterungen oder unautorisierten Kontexten verarbeitet werden.

### C. Timeout-Hygiene mit `AbortController` & Vertragsprüfung
```javascript
const controller = new AbortController();
const timeoutId = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);
try {
  const response = await fetch(HEALTH_ENDPOINT, {
    method: "GET",
    cache: "no-store",
    signal: controller.signal,
  });
  ...
} finally {
  clearTimeout(timeoutId);
}
```
* **`AbortController` + `finally`:** Bricht einen hängenden Socket nach `3000 ms` aktiv ab. Das `clearTimeout(timeoutId)` im `finally`-Block stellt sicher, dass bei schneller Antwort kein unnötiger Timer im Service Worker hängen bleibt.
* **Dreistufige Zustandsunterscheidung (`online` / `offline` / `error`):**
  - Netzwerkfehler oder Timeout landen im `catch`-Block → Zustand `"offline"` (Badge `OFF`).
  - Antwortet ein fremder Server auf Port 8000 (z. B. HTTP `500`, kein JSON oder `service !== "chromaflow-backend"`), wird das bewusst als Zustand `"error"` (Badge `ERR` / *„Vertragsfehler“*) gemeldet statt stillschweigend `"Verbunden"` anzuzeigen.

### D. Entkoppeltes UI-State-Management im Popup ([popup.js](../../extension/popup.js))
```javascript
statusBadgeEl.dataset.state = resolvedState;
statusLabelEl.textContent = STATE_LABELS[resolvedState] || "Unbekannt";
```
* Statt CSS-Klassennamen dynamisch zusammenzubauen, steuert `popup.js` den Zustand über das HTML5-`data-state`-Attribut (`[data-state="online"]`, `[data-state="offline"]` in [`popup.css`](../../extension/popup.css)).
* `Intl.DateTimeFormat("de-DE", ...)` formatiert den ISO-Zeitstempel lokalisiert als `HH:MM:SS`, ohne externe Datumsbibliotheken mitzuführen.

### E. Echte Browser-E2E-Tests mit Playwright & Worker-Thread-Uvicorn ([test_e2e.py](../../tests/extension/test_e2e.py))
```python
class _ThreadedUvicornServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        return
```
* **Playwright `launch_persistent_context` + `channel="chromium"`:** Chromium erlaubt das Laden entpackter Extensions (`--load-extension=...`) ausschließlich über einen persistenten Kontext mit vollem Chromium-Binary (`channel="chromium"`), nicht über einen Standard-Incognito-Kontext.
* **`install_signal_handlers` überschreiben:** Python erlaubt `signal.signal(...)` nur im Hauptthread. Da Uvicorn im E2E-Test parallel zu Playwright in einem Hintergrund-`threading.Thread` startet, wird das Signal-Registrieren im Test-Server sauber deaktiviert; das Herunterfahren steuert `server.should_exit = True`.
