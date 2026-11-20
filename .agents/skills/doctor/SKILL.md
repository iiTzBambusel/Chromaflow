---
name: doctor
description: >-
  Überprüft die Einsatzbereitschaft der Entwicklungsumgebung (WSL2, Python >= 3.10,
  Paketabhängigkeiten, Port 8000, Git-Synchronisation und automatisierte Tests).
  Verwende diesen Skill, wenn der Nutzer fragt: 'Bin ich arbeitsbereit?', 'Prüfe mein Setup',
  'Checke die Umgebung' oder wenn an einem neuen Rechner gearbeitet wird.
---

# Chromaflow Environment & Readiness Doctor

Dieser Skill führt eine vollständige Systemdiagnose durch, um sicherzustellen, dass die lokale WSL2-Umgebung arbeitsfähig ist und alle Tests grün sind.

## Anweisungen für den Agenten

1. **Diagnose-Skript ausführen:**
   Führe das Skript aus (prüft auch echten Remote-Sync via `git ls-remote` und offene Änderungen im Arbeitsbaum):
   ```bash
   python3 scripts/doctor.py
   ```
   Für eine reine, sofortige Prüfung von Python- und Paketversionen ohne Git-/Testlauf nutze:
   ```bash
   python3 scripts/doctor.py --versions
   ```
   Bei Rückfragen zum vollständigen Test-Detailgrad zusätzlich `pytest -v` (bzw. gezielt `pytest -v tests/backend` oder `pytest -v tests/extension`) ausführen sowie den Stand der nächsten offenen Etappe in `docs/PROJECT_PLAN.md` nachsehen.

2. **Ergebnis analysieren:**
   - **Alle Checks grün (Exit Code 0):** Bestätige dem Nutzer kurz und präzise den Einsatz- und Aktualitätsstand (Python-Version, Dependencies, Port 8000, lokaler Commit vs. `origin/main`, nächste offene Etappe in `docs/PROJECT_PLAN.md`, grüne Tests).
   - **Abhängigkeiten fehlen:**
     Installiere die fehlenden Pakete global in WSL2 via:
     ```bash
     pip install <fehlende-pakete> --break-system-packages
     ```
   - **Port 8000 belegt:**
     Prüfe, ob bereits ein FastAPI/Uvicorn-Server im Hintergrund läuft (`lsof -i :8000` oder `ss -tulpn | grep 8000`).
   - **Git nicht synchron:**
     Prüfe `git status` und schlage dem Nutzer `git pull origin main` oder `git push` vor.
   - **Pytest schlägt fehl:**
     Zeige die fehlschlagenden Tests und biete die direkte Fehlerbehebung an.

3. **Re-Test:**
   Wiederhole nach einer Behebung den Aufruf `python3 scripts/doctor.py`, um die Einsatzbereitschaft zu garantieren.
