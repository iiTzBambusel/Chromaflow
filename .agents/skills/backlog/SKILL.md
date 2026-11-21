---
name: backlog
description: >-
  Arbeitet kurz formulierte Produkt-, UX- oder Technik-Ideen gemeinsam mit dem
  Nutzer in einem strukturierten Grill-Me-Interview (via ask_question) anhand
  des aktuellen Codes aus und trägt die abgestimmte Idee konsistent in
  docs/BACKLOG.md ein. Verwende diesen Skill bei kurzen Ideenskizzen,
  '/backlog ...' oder wenn eine Idee für später ausgearbeitet und im Backlog
  gespeichert werden soll.
---

# Chromaflow Ideen-Workshop & Backlog (`Grill-Me` + `docs/BACKLOG.md`)

Dieser Skill verwandelt eine kurze Roh-Idee durch gezielte Rückfragen in einen entscheidungsreifen Backlog-Steckbrief unter `docs/BACKLOG.md`, ohne vorher Code umzubauen.

## Ablauf pro Idee

1. **Stiller Kontext-Check (vor der ersten Frage):**
   - Lies `docs/BACKLOG.md` (nächste freie `IDEA-XX`-Nummer und mögliche Überschneidungen), `docs/PROJECT_PLAN.md`, `docs/SECURITY.md` sowie bei UI-Themen `docs/STYLEGUIDE.md`.
   - Inspiziere relevante Quelldateien, falls sich technische Fragen bereits direkt aus dem Code beantworten lassen — frage **niemals** nach Fakten, die schon im Repository stehen.

2. **Interaktives Grill-Me-Interview (`ask_question`):**
   - Führe **1–3 kompakte Interview-Runden** mit jeweils `1–3` fokussierten Multiple-Choice-Fragen über das Werkzeug `ask_question` durch (empfohlene Option immer als erstes mit `(Recommended)` markieren).
   - Gehe genau die offenen Äste der Idee durch:
     1. **Problem & Zielbild:** Welcher konkrete Schmerz oder Wunsch steht im Vordergrund?
     2. **UX & Scope:** Schlanke Basislösung vs. komfortabler Ausbau (wo im UI/Backend greift die Idee)?
     3. **Architektur, Least-Privilege & Risiken:** Neue Browser-Permissions, MV3-CSP (`textContent`/lokale Assets), `96 kHz`-Dynamik, Backend-/DSP-Last?
     4. **Einordnung & Priorität:** Ziel (`Phase X / Etappe X.Y` oder `Unabhängig`), Priorität (`Hoch`, `Mittel`, `Niedrig`) und Reifegrad (`Ausgearbeitet` vs. `Someday / Maybe`).
   - Falls bei kreativen/offenen Punkten Freitext nötig ist (z. B. gewünschter Stil), kombiniere bzw. ergänze kurz im Chat. Beende das Interview sofort, sobald alle relevanten Entscheidungen geklärt sind.

3. **Abstimmung vor dem Speichern:**
   - **Größere / architekturrelevante Ideen:** Lege gemäß `AGENTS.md` ein kommentierbares `idea_<kurzname>.md`-Artifact (`RequestFeedback=true`, `UserFacing=true`) mit den getroffenen Entscheidungen vor.
   - **Kompakte Ideen:** Fasse den fertigen Steckbrief kurz und klar zusammen und hole das Go zum Eintragen ein.

4. **Strukturiert in `docs/BACKLOG.md` eintragen:**
   - Vergib die nächste fortlaufende ID (`IDEA-01`, `IDEA-02`, …) und füge den Steckbrief im passenden Abschnitt (`## Aktive Ideen (Ausgearbeitet)` oder `## Someday / Maybe`) ein.
   - Nutze einheitliche Metadaten (`Status`, `Priorität`, `Bezug`), *Problem & Zielbild*, *Abgestimmter Ansatz* und *Architektur- & Security-Hinweise*.

5. **Commit-Gate einhalten:**
   - Frage am Ende ausdrücklich, ob `docs/BACKLOG.md` sofort als atomarer Commit (`docs(backlog): add IDEA-XX ...`) committet und gepusht werden soll oder bis zum nächsten Etappen-Commit liegen bleibt.
