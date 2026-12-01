---
name: brave-verify
description: >-
  Verifiziert die Chromaflow Chromium-Extension live im laufenden Brave-Browser
  über den chrome-devtools MCP-Server (Port 9222). Verwende diesen Skill bei
  UI-/Extension-Änderungen oder wenn der Nutzer Live-Tests in Brave anfordert.
---

# Brave Live-Verifikation (`chrome-devtools`-MCP)

Dieses Runbook verhindert typische Schleifen beim Live-Testen der Extension zwischen WSL2-Backend und Windows-Brave.

## 1. Verbindung prüfen & ggf. kurz zum Start auffordern
1. Rufe zuerst `list_pages` auf dem `chrome-devtools` MCP-Server auf.
2. **Falls Brave nicht auf Port `9222` erreichbar ist (Connection-Fehler / Timeout):**
   - Nicht blind mehrfach neu versuchen!
   - Bitte den Nutzer freundlich mit dem fertigen PowerShell-Befehl, Brave im Debug-Modus zu starten, und warte auf sein kurzes Go:
     ```powershell
     Start-Process "C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe" -ArgumentList @(
         "--remote-debugging-port=9222",
         "--user-data-dir=$env:TEMP\brave-debug-profile"
     )
     ```
     *(Falls Brave pro Benutzer installiert ist, alternativ `"$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe"` nutzen; falls ein eigenes Debug-Profilverzeichnis verwendet wird, dieses statt `$env:TEMP\brave-debug-profile` angeben.)*

## 2. Extension-Check (`list_extensions` statt `chrome://extensions/`)
1. Rufe `list_extensions` auf, um die aktive Extension-ID zu lesen.
2. **Falls `list_extensions` „No unpacked extensions found“ meldet:** Nicht über `install_extension` (`Extensions.loadUnpacked`) mit WSL2-UNC-Pfaden (`\\wsl.localhost\...`) oder Linux-Pfaden versuchen (scheitert unter Windows-Brave mit `File path cannot be resolved`). Bitte den Nutzer stattdessen kurz, die Extension einmalig manuell über `brave://extensions` → *Entpackte Erweiterung laden* zu laden.
3. **Niemals** auf `chrome://extensions/` oder `brave://extensions/` navigieren — der `chrome-devtools`-MCP blockiert `chrome:`-URLs.
4. Für `chrome-extension://`-Navigation und Extension-Tools muss in `~/.gemini/config/mcp_config.json` unter `chrome-devtools.args` das Flag `"--categoryExtensions"` gesetzt sein.

## 3. Live-Verifikation von `popup.html`
1. **Backend (falls benötigt):** Prüfe, ob Port `8000` frei ist. Starte temporär `uvicorn backend.main:app --host 0.0.0.0 --port 8000` (bei Sandbox-Netzwerkisolation gegen Windows-Brave mit `BypassSandbox: true`, sonst zeigt Brave `OFFLINE`) und stoppe den Daemon am Ende wieder per `manage_task(kill)`.
2. **Extension neu laden:** Rufe `reload_extension` mit Parameter `id` (nicht `extensionId`) auf. Da ein Reload offene Extension-Tabs schließt, `popup.html` danach immer frisch per `new_page` öffnen.
3. **Popup öffnen:** Öffne `chrome-extension://<id>/popup.html` über `new_page`.
4. **Beide Zustände per `take_screenshot` (ohne `filePath`!) + `read_file` kontrollieren:**
   - **Wichtig:** `filePath` bei `take_screenshot` **weglassen** – Pfade außerhalb des Workspace-Roots werden mit `Access denied` abgelehnt, und Pfade im Repo erzeugen untracked PNG-Dateien. Ohne `filePath` liefert der MCP-Server den offloaded Bildpfad direkt für `read_file`.
   - **Layout-Maßstab:** `resize_page(380, 580)` stößt bei regulären Browser-Tabs an Braves Mindest-Fensterbreite; prüfe deshalb immer direkt `.popup-shell` via `getBoundingClientRect().height <= 580`.
   - **Idle-State:** Einheitliche Badge-Höhen, Abstände, Ausrichtung, Platzhalter (`BPM —`, `KEY —`, `GENRE —`) und Gesamthöhe `<= 580 px`.
   - **Active-State:** Live- bzw. Test-Daten, aktive Neon-Badges, scrollbare Listen, Links und fehlende Overflows.
5. **Logs & Netzwerk prüfen:** `list_console_messages` (`0` Errors) und `list_network_requests` kontrollieren.
6. **Performance-Check (bei Animations-, CSS- oder Live-UI-Änderungen):**
   - Im laufenden Active-State `performance_start_trace(pageId, reload=false, autoStop=false)` starten, 2–3 Sekunden Live-Updates (z. B. VU-Meter & Beat-Puls) laufen lassen, dann `performance_stop_trace(pageId)` ausführen.
   - Ergebnis auf `CLS: 0.00` sowie auffällige Long-Task-/Layout-Insights prüfen (bei vorhandenen Insights gezielt `performance_analyze_insight` aufrufen).

## 4. Sauberes Cleanup
1. Simulierte Testwerte in `chrome.storage.local` wieder auf `idle` zurücksetzen.
2. Geöffneten Extension-Test-Tab per `close_page` schließen *(Hinweis: Falls es der letzte offene Tab in Brave ist, verweigert Brave das Schließen ohne Fehler – einfach offen lassen)*.
3. Temporär gestarteten Backend-Task beenden, damit Port `8000` wieder frei ist.
