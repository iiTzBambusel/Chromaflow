---
name: etappe
description: >-
  Führt strukturiert durch die nächste offene Etappe aus docs/PROJECT_PLAN.md
  inklusive Vorab-Erklärung, Code-Implementierung, Tests, Konzept-Dokumentation,
  Doctor-Check und Commit-Gate. Verwende diesen Skill, wenn der Nutzer sagt:
  'nächste Etappe', 'weiter mit Phase ...' oder 'lass uns Etappe X starten'.
---

# Chromaflow Etappen-Runbook

Dieser Skill strukturiert den kompletten Ablauf für jede Etappe in Chromaflow, damit Architektur, Didaktik, Tests und Dokumentation konsistent bleiben.

## Ablauf pro Etappe

1. **Nächste Etappe identifizieren:**
   - Lies `docs/PROJECT_PLAN.md` und suche den ersten unerledigten Punkt (`- [ ]`).
   - Prüfe kurz `docs/BACKLOG.md`, ob ausgearbeitete Ideen mit passendem `Bezug:` auf diese Etappe vorgemerkt sind, und frage den Nutzer vor Erstellung des Plan-Artifacts, ob davon etwas aufgenommen werden soll.
   - Bei Extension-, UI- oder Security-Etappen zusätzlich `docs/STYLEGUIDE.md` und `docs/SECURITY.md` vorab prüfen.
   - Prüfe installierte Python- und Paket-Versionen bei Bedarf über `python3 scripts/doctor.py --versions` (keine Ad-hoc-`python3 -c`-Befehle) und kläre, ob neue Python- oder Browser-Abhängigkeiten nötig sind.

2. **Didaktik vorab (Pflicht laut AGENTS.md):**
   - Erkläre dem Nutzer kurz und präzise *was* gebaut wird, *warum* und welche Design-Entscheidungen anstehen, bevor Dateien erstellt oder geändert werden.
   - **YAGNI beim Scope-Zuschnitt:** Keine ungenutzten Schnittstellen oder Packaging-Assets „auf Vorrat“ ohne aktiven Client einbauen (z. B. API-Key-Header oder Remote-ZIP erst zusammen mit dem zugehörigen Server-/Client-Meilenstein).
   - Bei Echtzeit-Audio- oder Katalog-/Daten-Features bereits im Planungs-Schritt **Live-Jitter/Hysterese** (wann bleibt die Anzeige stabil/gelockt?) sowie **Daten-Skalierung** (lokaler Seed vs. großer Datensatz) explizit klären.
   - Lege den Etappen-Plan (inkl. Design-Entscheidungen, Dateiliste und Verifikationsplan) standardmäßig als `implementation_plan.md`-Artifact (`RequestFeedback=true`) vor, damit der Nutzer direkt über Zeilenkommentare freigeben kann.
   - Teile größere Etappen in kleine, nachvollziehbare Schritte auf.

3. **Implementierung & Absicherung:**
   - Neue Bibliotheks-Features (z. B. `librosa`, FastAPI, Browser-APIs) über `python3 scripts/doctor.py --versions`, Quellcode-Inspektion oder gezielte `pytest`-Tests verifizieren – keine mehrzeiligen Ad-hoc-`python3 -c`-Snippets ausführen.
   - Bei DSP-Modulen: Parameter frühzeitig gegen synthetische Signale (`backend/synth.py`) und automatisierte Tests validieren.
   - Bei neuen ausführbaren Skripten/Entry-Points: direkten Aufruf via `python3 <datei>.py` ohne `PYTHONPATH=.` absichern (Subprocess-Test aus `/tmp`).

4. **Automatisierte Tests & Doctor:**
   - Führe `pytest -v`, `python3 scripts/smoke_test_server.py` (bei Backend-Änderungen), `python3 scripts/check_version_sync.py`, `pip-audit -r requirements-dev.txt` (bei Dependency-/Release-Änderungen) und `python3 scripts/doctor.py` immer **sequenziell** (Port `8000`) aus und zeige das vollständige Ergebnis unaufgefordert im Chat.
   - **Dual-Katalog-Pflicht (`tracks.db` vs. CI-Seed):** Da `data/tracks.db` gitignored ist, läuft GitHub Actions immer gegen den kleinen Seed-Katalog. Änderungen an Matching, Shuffle oder Katalog-Tests müssen explizit auch mit `db_path=None` (inkl. Randfall `total_candidates <= limit`) abgesichert werden.

5. **Dokumentation synchron halten:**
   - Erstelle bzw. aktualisiere das Konzept-Dokument in `docs/concepts/0X_*.md` mit einheitlicher Struktur:
     1. Theoretische & mathematische Grundlagen (inklusive Mermaid-Diagramm)
     2. Dedizierter Abschnitt `Programmtechnische Code-Analyse (Code Deep Dive)`
   - Aktualisiere `README.md` (Abhängigkeiten, Endpunkte, Konzept-Link), `scripts/doctor.py` (`REQUIRED_PACKAGES`) sowie – bei betroffenen Punkten – `docs/SECURITY.md`, `docs/STYLEGUIDE.md` und ggf. umgesetzte Einträge in `docs/BACKLOG.md`.
   - Hake die Etappe in `docs/PROJECT_PLAN.md` ab (`[x]`).

6. **Code-Walkthrough & Commit-Gate:**
   - Erkläre den geschriebenen Code programmtechnisch (Zeilen, Datenfluss, genutzte Sprach-/Bibliotheksfeatures) und stelle einen kurzen Verständnis-Check zu **Architektur, Datenfluss oder Code-Verhalten** (keine abstrakten Mathe-Abfragen).
   - Bei Etappen mit manuell testbaren Browser-/UI- oder Live-Audio-Änderungen (oder auf Nachfrage): lege zusätzlich einen pro Testfall kommentierbaren Prüfplan als `test_plan.md`-Artifact (`RequestFeedback=true`) an.
   - Führen Hinweise aus einem `test_plan.md`-Review zu Code- oder UI-Korrekturen, werden betroffene Doku/Prüfplan angepasst und `pytest -v` sowie `python3 scripts/doctor.py` erneut vollständig grün vorgelegt.
   - Erst nach explizitem Nutzer-Go committen und pushen — frage am Ende klar nach **Commit & Push** zusammen (oder liefere fertige atomare `git add`/`git commit`/`git push`-Befehle, falls `.git` in der Sandbox schreibgeschützt ist).
