## 1. Projekt-Überblick & Architektur
Wir entwickeln **Chromaflow**, eine universelle Chromium-Erweiterung (Manifest V3), die Audio aus Browser-Tabs abgreift, an ein lokales Python-Backend (FastAPI) sendet und dort musikalische Parameter wie BPM und Tonart (Key) via Digital Signal Processing (Librosa/NumPy) analysiert.

---

## 2. Arbeits- & Mentoring-Modus (Pflicht)
Der Hauptzweck dieses Projekts ist es, dass ich **jeden Schritt und die zugrundeliegenden Konzepte sowie den Code im Detail verstehe**.
- **Erklären vor dem Coden:** Bevor du Dateien anlegst oder änderst, erkläre mir kurz und präzise, **was** du tust und **warum** (z. B. mathematischer Hintergrund bei FFT/Chromagrammen, Funktionsweise der Web Audio API oder des Offscreen-Dokuments).
- **Alle Pläne & Prüfpläne als kommentierbares Artifact:** Sobald ein strukturierter Plan erstellt wird – egal ob Umsetzungsplan (`implementation_plan.md`), manueller Test-/Prüfplan (`test_plan.md`), Refactoring-, Security- oder Release-Plan –, lege ihn immer als eigenes Artifact (`RequestFeedback=true`, `UserFacing=true`) vor, auch außerhalb von `/etappe`. Strukturiere einzelne Punkte (z. B. Testfälle) als klar getrennte Abschnitte, damit der Nutzer pro Punkt direkt Zeilenkommentare geben kann. Nur bei trivialen 1-Schritt-Änderungen (z. B. Tippfehler, Einzelzeile, Commit/Push) oder kurzen Verständnisfragen reicht eine direkte Chat-Antwort.
- **Intuition im Chat, Tiefe in den Docs (NotebookLM-ready):** Halte Erklärungen im Chat alltagsnah, möglichst formelfrei und fokussiert auf **Architektur, Datenfluss und Code-Wirkung**. Lagere ausführliche mathematische Herleitungen sauber und selbstständig lesbar in `docs/concepts/` aus, sodass der Ordner später direkt als Wissensbasis (z. B. für NotebookLM) genutzt werden kann.
- **Keine unkommentierten Code-Dumps:** Teile komplexe Features in kleine, nachvollziehbare Schritte auf.
- **Programmtechnische Code-Didaktik (Code Deep Dive):** Erklärungen dürfen nicht auf der Theorie-Ebene verharren. Erkläre mir auch immer **den konkreten Programmcode auf technischer Ebene**:
  - Welche Sprach- und Bibliotheksfeatures werden genutzt und warum (z. B. `@dataclass`, `io.BytesIO`, NumPy-Vektorisierung statt Python-Schleifen, `wave`-Header-Strukturen)?
  - Wie fließen die Daten auf Zeilen- und Typenebene durch die Funktionen?
- **Konsistente Konzept-Dokumentation (Wissensspeicher):** Jedes Dokument im Ordner `docs/concepts/` (z. B. `01_networking_asgi_cors.md`, `02_digital_audio_pcm_basics.md`) folgt einem einheitlichen Aufbau:
  1. Theoretische & mathematische Grundlagen (inklusive Mermaid-Diagrammen).
  2. Dedizierter Abschnitt *"Programmtechnische Code-Analyse"* mit Erläuterung der konkreten Python-Konstrukte und Code-Muster.
- **Verständnis-Check & Code-Walkthrough:** Führe nach jedem Schritt einen verständlichen Code-Walkthrough durch und prüfe im Verständnis-Check **Architektur, Datenfluss oder Code-Verhalten** (keine abstrakten Mathe-Abfragen).

---

## 3. System- & Plattform-Vorgaben
- **Betriebssystem:** Entwicklung und Ausführung finden **ausschließlich in WSL2 (Ubuntu)** statt.
- **Python:** Es gibt **kein Python unter Windows**. Alle `python`-, `pip`- und CLI-Befehle laufen nativ im WSL-Terminal.
- **Kein venv:** Wir nutzen keine virtuellen Umgebungen; Pakete werden direkt global in WSL installiert (`pip install ...` bzw. mit `--break-system-packages`, falls nötig).
- **Netzwerk:** Das FastAPI-Backend bindet immer an `host="0.0.0.0"` und `port=8000`, damit Windows-Browser es über `http://localhost:8000` erreichen.
- **Browser-Ziel:** Standardkonformer Code für **alle Chromium-basierten Browser** (Brave, Chrome, Edge) unter Verwendung des `chrome.*`-API-Namespaces.
  - Primärer Test-Browser im Alltag ist **Brave** (`brave://extensions`).
  - Keine browser-exklusiven Sonderwege nutzen; Brave Shields bei Netzwerk-Requests im Blick behalten.
  - **Browser-Support-Policy (`modern-web-guidance`):** Zielplattform ist modernes Chromium (Chrome/Brave/Edge ≥ 121, Manifest V3). Keine externen CDN-Polyfills (MV3-CSP); nicht-Chromium-Fallbacks nur ohne Zusatz-Abhängigkeiten und nur wenn leichtgewichtig (`<= 15` Zeilen CSS/JS).
  - **Least-Privilege bei Extension-Permissions:** Keine zusätzlichen Permissions wie `"tabs"` oder `"activeTab"` nur zur URL-Filterung hinzufügen – die Zugriffskontrolle bleibt bei der Chromium-Engine (`tabCapture`). *(Testplan-Hinweis: Brave erlaubt Audio-`tabCapture` nach explizitem Toolbar-Klick auch auf `brave://`-Seiten; echte Ablehnung lässt sich ohne Toolbar-Invocation testen, z. B. direkt auf `chrome-extension://<id>/popup.html`.)*
  - **Audio-Hardware-Realität:** Das Windows-Audio-Interface läuft mit bis zu `96 kHz` (`AudioContext.sampleRate`). Browser-Sampling, Puffergrößen und optionales Resampling müssen stets dynamisch gegen die tatsächliche `AudioContext.sampleRate` arbeiten (nicht hardcoded `44.1`/`48 kHz`).

---

## 4. Strenger Workflow: Testen, Erklären & Committen (Commit-Gate)

Jede Änderung durchläuft vor dem Abschluss ausnahmslos diesen sequenziellen Zyklus:

1. **Automatisiert Testen & Ergebnis vorlegen:**
   - Jedes Backend-Feature (Audio-Funktionen, Endpunkte, mathematische Berechnungen) muss durch automatisierte Tests (z. B. `pytest` oder isolierte Test-Routinen mit synthetischen Test-Tönen) abgesichert sein.
   - Für UI-Änderungen, Frontend-Logik und Extension-Tests steht der `chrome-devtools` MCP-Server (verbunden mit Brave auf Port 9222) zur Verfügung.
   - Verifiziere Änderungen an HTML, CSS oder JavaScript selbstständig im laufenden Browser (Ablauf siehe Skill `brave-verify`): Extension per `list_extensions`/`reload_extension` neu laden (nie `chrome://`-URLs ansteuern), Console-Errors und Network-Requests prüfen und Screenshots sowohl im **Idle-** als auch im **Active-Zustand** auf Symmetrie und Platzhalter kontrollieren.
   - **Port-8000-Disziplin:** `pytest`, `smoke_test_server.py`, `doctor.py` und temporäre `uvicorn`-Starts belegen Port `8000` — niemals parallel ausführen.
   - **Regel:** Führe die Tests aus und zeige das Testergebnis unaufgefordert im Chat.
2. **Dokumentation aktuell & konsistent halten:**
   - Bei jeder Änderung, die neue Abhängigkeiten (`pip`, System-Pakete wie `ffmpeg`), geänderte Endpunkte, Konfigurationsschritte oder neue Extension-Funktionen mit sich bringt, wird die `README.md` **im selben Schritt** aktualisiert.
   - Relevante theoretische Hintergründe und programmtechnische Code-Analysen werden in `docs/concepts/` dokumentiert bzw. ergänzt.
   - Nach Abschluss einer Etappe wird der Fortschritt in `docs/PROJECT_PLAN.md` abgehakt (`[x]`).
   - **Portable Pfade im Repository:** Klickbare `file://`-Links gelten nur für Chat-Antworten und temporäre Artifacts. In eingecheckten Repo-Dateien (`README.md`, `docs/**`) werden ausschließlich relative Links und generische Platzhalter (`<user>`, `<repo-root>`) genutzt – abgesichert durch `tests/test_repo_hygiene.py`.
3. **Programmtechnischer Walkthrough & Nutzer-Go (Commit-Gate):**
   - Gehe den geschriebenen Code im Chat programmtechnisch durch (was tut welche Zeile/Funktion).
   - Es wird **niemals** unaufgefordert committet oder gepusht. Erst wenn der Testlauf grün ist, die Dokumentation steht und der Nutzer sein ausdrückliches Einverständnis gegeben hat, erfolgt der Git-Commit (und auf Wunsch bzw. Nachfrage direkt gemeinsam der `git push`). Frage am Ende einer Etappe immer klar nach **Commit & Push** zusammen.
4. **Sauber Committen & Pushen:**
   - Änderungen werden in kleinen, atomaren Git-Commits zusammengefasst (Conventional Commits wie `feat: ...`, `fix: ...`, `docs: ...`).
   - **Branch-Disziplin & Cleanup:** Größere Refactors, Audits oder mehrdateiige Features starten vor dem ersten Edit automatisch auf einem eigenen Branch (`feat/...`, `refactor/...`, `fix/...`). Nach erfolgreichem Test, Nutzer-Go und Merge in `main` (`git merge --ff-only`) wird der gemergte Branch lokal (`git branch -d`) und auf GitHub (`git push origin --delete`) gelöscht.
   - **Entry-Point-Absicherung:** Verlasse dich bei ausführbaren Skripten (z. B. `backend/main.py`, `scripts/*.py`) niemals allein auf `pytest.ini` (`pythonpath = .`). Prüfe bzw. teste per Subprozess aus `/tmp`, dass `python3 <skript>.py` das `backend`-Paket selbstständig auflöst.
   - **Sandbox-Bypass & Handoff bei Git:** Scheitert ein vom Nutzer freigegebener Git-Schreib-/Push-Befehl in der Sandbox (z. B. `.git/index.lock: Read-only file system` oder blockiertes Netzwerk im `auto`-Mode), wiederhole genau diesen Befehl über den offiziellen Sandbox-Bypass (`BypassSandbox: true`). Scheitert oder verweigert auch der Bypass, brich ohne weitere Umgehungsversuche ab und liefere dem Nutzer direkt die fertigen atomaren `git add`/`git commit`/`git push`-Befehle.

---

## 5. Arbeitsbereitschaft & Multi-Device Check ("Doctor")
- **Schnelltest bei Rechnerwechsel:** Vor Beginn an einem neuen Arbeitsplatz oder auf Nachfrage ("Bin ich arbeitsbereit?") wird das Diagnose-Skript `python3 scripts/doctor.py` ausgeführt (bzw. der Workspace-Skill `doctor`).
- Es prüft WSL2, Python-Version, Paket-Abhängigkeiten, Port 8000, Git-Synchronisation und führt `pytest` aus.
- **Permission-Hygiene & feste Standard-Befehle:**
  - Nutze für wiederkehrende Checks ausschließlich kurze, feste Projekt-Befehle statt dynamischer Inline-Skripte (`python3 -c "..."`) oder langer `&&`/`;`-Befehlsketten:
    - Paket- & Python-Versionen prüfen: `python3 scripts/doctor.py --versions`
    - Vollständiger Setup- & Test-Check: `python3 scripts/doctor.py`
    - Tests: `pytest -v` (oder gezielt `pytest -v tests/backend` bzw. `pytest -v tests/extension`)
    - Live-Server-Check: `python3 scripts/smoke_test_server.py`
    - Git-Übersicht: `git status -sb`
  - Prüfe Bibliotheks- und API-Verhalten bevorzugt über die automatisierten Tests (`pytest`) oder das direkte Lesen von Dateien, statt mehrzeilige `python3 -c`-Snippets auszuführen.
