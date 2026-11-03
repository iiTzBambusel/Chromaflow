# Chromaflow

Real-time audio analysis browser extension (BPM, musical key & metadata) powered by a local Python FastAPI backend.

---

## Wissensspeicher & Konzepte (Didaktische Dokumentation)

Zu jedem Entwicklungsschritt und architektonischen Konzept existieren begleitende Dokumentationen mit Diagrammen und theoretischen Hintergründen:

- [Konzept 01: Networking, ASGI & CORS](docs/concepts/01_networking_asgi_cors.md) – WSGI vs. ASGI (Uvicorn), WSL2-Netzwerkbrücke (`0.0.0.0`) und Cross-Origin Resource Sharing.

---

## Backend Entwicklung (WSL2)

### 1. Abhängigkeiten installieren
In WSL2 (Ubuntu):
```bash
pip install fastapi uvicorn httpx pytest --break-system-packages
```

### 2. Backend starten
```bash
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
# oder direkt:
python3 backend/main.py
```
Das Backend ist nun unter `http://localhost:8000` sowohl in WSL2 als auch im Windows-Browser erreichbar.

### 3. Tests ausführen
```bash
pytest -v backend/tests
```

### 4. Endpunkte
| Methode | Pfad | Beschreibung | Beispiel-Antwort |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Server-Status und Healthcheck | `{"status": "ok", "service": "chromaflow-backend"}` |


