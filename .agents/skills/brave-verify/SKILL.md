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
2. **Niemals** auf `chrome://extensions/` oder `brave://extensions/` navigieren — der `chrome-devtools`-MCP blockiert `chrome:`-URLs.
3. Für `chrome-extension://`-Navigation und Extension-Tools muss in `~/.gemini/config/mcp_config.json` unter `chrome-devtools.args` das Flag `"--categoryExtensions"` gesetzt sein.

## 3. Live-Verifikation von `popup.html`
1. **Backend (falls benötigt):** Prüfe, ob Port `8000` frei ist. Wenn du temporär `uvicorn backend.main:app --host 0.0.0.0 --port 8000` startest, muss der Server für Windows-Brave erreichbar laufen und am Ende wieder gestoppt werden.
2. **Extension neu laden:** Rufe `reload_extension` mit der ID aus `list_extensions` auf.
3. **Popup öffnen:** Öffne `chrome-extension://<id>/popup.html` über `new_page`.
4. **Beide Zustände per `take_screenshot` + `read_file` kontrollieren:**
   - **Idle-State:** Einheitliche Badge-Höhen, Abstände, Ausrichtung, Platzhalter (`BPM —`, `KEY —`, `GENRE —`) und Gesamthöhe `<= 580 px`.
   - **Active-State:** Live- bzw. Test-Daten, aktive Neon-Badges, scrollbare Listen, Links und fehlende Overflows.
5. **Logs & Netzwerk prüfen:** `list_console_messages` (`0` Errors) und `list_network_requests` kontrollieren.

## 4. Sauberes Cleanup
1. Simulierte Testwerte in `chrome.storage.local` wieder auf `idle` zurücksetzen.
2. Geöffneten Extension-Test-Tab per `close_page` schließen.
3. Temporär gestarteten Backend-Task beenden, damit Port `8000` wieder frei ist.
