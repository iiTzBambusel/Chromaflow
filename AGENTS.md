## 1. Projekt-Überblick & Architektur
Wir entwickeln **Chromaflow**, eine universelle Chromium-Erweiterung (Manifest V3), die Audio aus Browser-Tabs abgreift, an ein lokales Python-Backend (FastAPI) sendet und dort musikalische Parameter wie BPM und Tonart (Key) via Digital Signal Processing (Librosa/NumPy) analysiert.

---

## 2. Arbeits- & Mentoring-Modus (Pflicht)
Der Hauptzweck dieses Projekts ist es, dass ich **jeden Schritt und die zugrundeliegenden Konzepte verstehe**.
- **Erklären vor dem Coden:** Bevor du Dateien anlegst oder änderst, erkläre mir kurz und präzise, **was** du tust und **warum** (z. B. mathematischer Hintergrund bei FFT/Chromagrammen, Funktionsweise der Web Audio API oder des Offscreen-Dokuments).
- **Keine unkommentierten Code-Dumps:** Teile komplexe Features in kleine, nachvollziehbare Schritte auf.
- **Konzept-Dokumentation (Wissensspeicher):** Jedes neue theoretische, architektonische oder mathematische Konzept wird zusätzlich in einer dedizierten Markdown-Datei im Ordner `docs/concepts/` (z. B. `01_networking_asgi_cors.md`, `02_digital_audio_pcm_basics.md`) mit klaren Erklärungen und Diagrammen nachschlagbar dokumentiert.
- **Verständnis-Check:** Frage mich nach einem logischen Teilschritt kurz, ob die Logik klar ist, bevor wir weitermachen.

---

## 3. System- & Plattform-Vorgaben
- **Betriebssystem:** Entwicklung und Ausführung finden **ausschließlich in WSL2 (Ubuntu)** statt.
- **Python:** Es gibt **kein Python unter Windows**. Alle `python`-, `pip`- und CLI-Befehle laufen nativ im WSL-Terminal.
- **Kein venv:** Wir nutzen keine virtuellen Umgebungen; Pakete werden direkt global in WSL installiert (`pip install ...` bzw. mit `--break-system-packages`, falls nötig).
- **Netzwerk:** Das FastAPI-Backend bindet immer an `host="0.0.0.0"` und `port=8000`, damit Windows-Browser es über `http://localhost:8000` erreichen.
- **Browser-Ziel:** Standardkonformer Code für **alle Chromium-basierten Browser** (Brave, Chrome, Edge) unter Verwendung des `chrome.*`-API-Namespaces.
  - Primärer Test-Browser im Alltag ist **Brave** (`brave://extensions`).
  - Keine browser-exklusiven Sonderwege nutzen; Brave Shields bei Netzwerk-Requests im Blick behalten.

---

## 4. Strenger Workflow: Testen, Dokumentieren & Committen

Jede Änderung durchläuft vor dem Abschluss ausnahmslos diesen Zyklus:

1. **Automatisiert Testen:**
   - Jedes Backend-Feature (Audio-Funktionen, Endpunkte, mathematische Berechnungen) muss durch automatisierte Tests (z. B. `pytest` oder isolierte Test-Routinen mit synthetischen Test-Tönen) abgesichert sein.
   - **Regel:** Es wird niemals Code committet oder gepusht, der nicht vorher erfolgreich in WSL durchgetestet wurde. Führe die Tests aus und zeige das Ergebnis.
2. **Dokumentation aktuell halten:**
   - Bei jeder Änderung, die neue Abhängigkeiten (`pip`, System-Pakete wie `ffmpeg`), geänderte Endpunkte, Konfigurationsschritte oder neue Extension-Funktionen mit sich bringt, wird die `README.md` **im selben Schritt** aktualisiert.
   - Relevante theoretische Hintergründe werden in `docs/concepts/` dokumentiert bzw. ergänzt.
   - Nach Abschluss einer Etappe wird der Fortschritt in `docs/PROJECT_PLAN.md` abgehakt (`[x]`).
3. **Sauber Committen & Pushen:**
   - Änderungen werden in kleinen, atomaren Git-Commits zusammengefasst (Conventional Commits wie `feat: ...`, `fix: ...`, `docs: ...`).
   - Erst nach grünem Testlauf und aktualisierter Dokumentation wird der Commit erstellt und gepusht.

---

## 5. Arbeitsbereitschaft & Multi-Device Check ("Doctor")
- **Schnelltest bei Rechnerwechsel:** Vor Beginn an einem neuen Arbeitsplatz oder auf Nachfrage ("Bin ich arbeitsbereit?") wird das Diagnose-Skript `python3 scripts/doctor.py` ausgeführt (bzw. der Workspace-Skill `doctor`).
- Es prüft WSL2, Python-Version, Paket-Abhängigkeiten, Port 8000, Git-Synchronisation und führt `pytest` aus.
