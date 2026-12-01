# Konzept 13: Security-Hardening, SemVer-Sync, `pip-audit` & CI/CD-Release-Pipeline

Dieses Dokument beschreibt das finale Produktions-Hardening für den lokalen Betrieb von Chromaflow (`v1.0.0-rc.1`), den Instant-First-Paint-Popup-Start, die automatisierte Dependency- und Versionsprüfung sowie die Least-Privilege-CI/CD-Pipeline auf GitHub.

---

## 1. Theoretische & architektonische Grundlagen

### 1.1 Defense-in-Depth für lokale Backends
Auch ein lokal laufender Webservice (`0.0.0.0:8000`) teilt sich den Browser des Nutzers mit beliebigen Webseiten aus anderen Tabs. Neben der Basishärtung (CORS-Allowlist, aktiver Cross-Origin-Guard `HTTP 403`, `10 MiB` Upload-Limit) ergänzt Chromaflow drei weitere Schutzschichten:

1. **Fail-Closed Extension-ID-Pinning (`CHROMAFLOW_ALLOWED_EXTENSION_IDS`):** Standardmäßig erlaubt das Backend jede gültige 32-Zeichen-Chromium-Extension (`^[a-p]{32}$`). Über die optionale Umgebungsvariable lässt sich der Zugriff exakt auf eine oder mehrere eigene Extension-IDs verengen. **Fail-Closed** bedeutet: Ein Tippfehler in der Konfiguration wirft beim Start sofort einen `ValueError`, statt stillschweigend auf „alle Extensions erlauben“ zurückzufallen.
2. **Deaktivierbare OpenAPI-Dokumentation (`CHROMAFLOW_ENABLE_DOCS`):** Interaktive Swagger-Oberflächen (`/docs`, `/redoc`, `/openapi.json`) sind im Dev-Modus praktisch, werden aber bei `CHROMAFLOW_RELOAD=false` automatisch abgeschaltet (`HTTP 404`), um unnötige Angriffsfläche und Schema-Leaks zu vermeiden.
3. **Browser-Schutzheader:** `Referrer-Policy: no-referrer` und `X-Frame-Options: DENY` ergänzen `X-Content-Type-Options: nosniff` und `Cache-Control: no-store`.

### 1.2 SemVer & Chromium Manifest-V3-Besonderheit (`version` vs. `version_name`)
Chromium erlaubt im Feld `"version"` von [manifest.json](../../extension/manifest.json) ausschließlich bis zu vier numerische Segmente (`"1.0.0"`), **keine** Pre-Release-Suffixe wie `"-rc.1"`. Das offizielle MV3-Feld `"version_name"` nimmt hingegen das vollständige SemVer-Label (`"1.0.0-rc.1"`) auf. Ein zentrales Sync-Skript ([check_version_sync.py](../../scripts/check_version_sync.py)) prüft vor jedem Push und Release, ob Backend (`APP_VERSION`), Extension (`version` + `version_name`), [CHANGELOG.md](../../CHANGELOG.md) und Git-Tag exakt zusammenpassen.

### 1.3 Supply-Chain-Audit (`pip-audit`) & Least-Privilege CI/CD
Drittanbieter-Pakete bringen transitive Abhängigkeiten mit. `pip-audit` prüft alle installierten Pakete gegen die PyPI-/OSV-Schwachstellendatenbanken. In GitHub Actions laufen Tests und `pip-audit` mit minimalen `permissions: { contents: read }`; erst der finale Release-Job (`publish-release`) erhält `contents: write` nach grünem Quality Gate.

```mermaid
flowchart LR
    Tag["Git Tag push (v1.0.0-rc.1)"] --> Gate["Quality Gate (contents: read)"]
    Gate --> Sync["check_version_sync.py --tag"]
    Gate --> Pytest["pytest -v (Backend + E2E + Hygiene)"]
    Gate --> Smoke["smoke_test_server.py"]
    Gate --> Audit["pip-audit (CVE Check)"]
    Sync --> Publish
    Pytest --> Publish
    Smoke --> Publish
    Audit --> Publish["publish-release (contents: write)"]
    Publish --> GH["GitHub Pre-Release / Release + Notes"]
```

---

## 2. Programmtechnische Code-Analyse (Code Deep Dive)

### 2.1 App-Factory `create_app()` & Fail-Closed Origin-Pinning ([main.py](../../backend/main.py))
- `parse_allowed_extension_ids(raw)` zerlegt die kommagetrennte Umgebungsvariable, entfernt Leerzeichen und validiert jeden einzelnen Eintrag per `re.compile(r"^[a-p]{32}$").fullmatch(...)`. Bereits ein ungültiger Eintrag bricht den Start mit `ValueError` ab.
- `create_app(allowed_extension_ids=None, enable_docs=None)` kapselt `FastAPI(...)`, `security_middleware` und `CORSMiddleware`, während die zustandsbehafteten Singletons (`buffer_manager`, `cover_proxy_cache`, `track_service`, `matching_engine`) auf Modulebene bleiben. So können Tests mehrere isolierte App-Instanzen mit unterschiedlichen Env-Variablen erzeugen, ohne dass bestehende Monkeypatches brechen.

### 2.2 Instant-First-Paint Hydration in [popup.js](../../extension/popup.js)
- Statt vor dem ersten `renderStudioUi()` auf vier parallele Service-Worker-Roundtrips (`Promise.allSettled`) und ein potenzielles `3000 ms` Health-Timeout zu warten, liest `init()` zuerst in einem einzigen `chrome.storage.local.get([...])` alle gecachten Snapshots (`< 2 ms`) und rendert sofort.
- Erst danach laufen `GET_CAPTURE_STATE` (Offscreen-Reconciliation), `readActiveTabInfo()` und `runLiveCheck()` asynchron nach und aktualisieren bei Abweichungen gezielt die UI.

### 2.3 AST-basierter Versions-Check ([check_version_sync.py](../../scripts/check_version_sync.py))
- `extract_backend_version()` liest `APP_VERSION` per Python-Standardbibliothek `ast.parse(...)` aus [main.py](../../backend/main.py), statt `backend.main` zu importieren. Dadurch läuft der Check in unter `50 ms` ohne `librosa`/`numpy`-Import und funktioniert identisch aus `/tmp` ohne `PYTHONPATH=.`.

### 2.4 Native `gh release create`-Integration ([release.yml](../../.github/workflows/release.yml))
- Der Release-Workflow verzichtet auf externe Third-Party-Release-Actions und nutzt das vorinstallierte GitHub-CLI `gh release create` mit `GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}`. Erkennt die Bash-Regex `-(rc|beta|alpha)` im Tag-Namen ein Pre-Release-Suffix, wird automatisch `--prerelease` gesetzt; die Kategorisierung erfolgt über [release.yml](../../.github/release.yml).
