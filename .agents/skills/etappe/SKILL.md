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
   - Prüfe, welche neuen Python- oder Browser-Abhängigkeiten nötig sind.

2. **Didaktik vorab (Pflicht laut AGENTS.md):**
   - Erkläre dem Nutzer kurz und präzise *was* gebaut wird, *warum* und welche Design-Entscheidungen anstehen, bevor Dateien erstellt oder geändert werden.
   - Teile größere Etappen in kleine, nachvollziehbare Schritte auf.

3. **Implementierung & Absicherung:**
   - Bei DSP-Modulen: Parameter frühzeitig gegen synthetische Signale (`backend/synth.py`) und automatisierte Tests validieren.
   - Bei neuen ausführbaren Skripten/Entry-Points: direkten Aufruf via `python3 <datei>.py` ohne `PYTHONPATH=.` absichern (Subprocess-Test aus `/tmp`).

4. **Automatisierte Tests & Doctor:**
   - Führe `pytest -v backend/tests` und `python3 scripts/doctor.py` aus und zeige das vollständige Ergebnis unaufgefordert im Chat.

5. **Dokumentation synchron halten:**
   - Erstelle bzw. aktualisiere das Konzept-Dokument in `docs/concepts/0X_*.md` mit einheitlicher Struktur:
     1. Theoretische & mathematische Grundlagen (inklusive Mermaid-Diagramm)
     2. Dedizierter Abschnitt `Programmtechnische Code-Analyse (Code Deep Dive)`
   - Aktualisiere `README.md` (Abhängigkeiten, Endpunkte, Konzept-Link) und `scripts/doctor.py` (`REQUIRED_PACKAGES`).
   - Hake die Etappe in `docs/PROJECT_PLAN.md` ab (`[x]`).

6. **Code-Walkthrough & Commit-Gate:**
   - Erkläre den geschriebenen Code programmtechnisch (Zeilen, Datenfluss, genutzte Sprach-/Bibliotheksfeatures) und stelle einen kurzen Verständnis-Check.
   - Erst nach explizitem Nutzer-Go committen (oder fertige atomare `git add`/`git commit`/`git push`-Befehle liefern, falls `.git` in der Sandbox schreibgeschützt ist).
