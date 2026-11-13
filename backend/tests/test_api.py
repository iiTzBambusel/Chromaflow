import subprocess
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app)


def test_health_check_returns_ok():
    """Verify that /health responds with 200 and expected payload."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "chromaflow-backend",
    }


def test_cors_headers_present():
    """Verify that CORS headers allow external origins (browser extensions)."""
    origin = "chrome-extension://test-extension-id"
    response = client.get("/health", headers={"Origin": origin})
    assert response.status_code == 200
    # Starlette CORSMiddleware echoes the allowed origin when allow_credentials=True
    assert response.headers.get("access-control-allow-origin") == origin
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_main_resolves_backend_package_when_run_as_script():
    """Verify backend/main.py can be imported when only backend/ is on sys.path."""
    backend_dir = Path(__file__).resolve().parent.parent
    project_root = backend_dir.parent
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                f"sys.path = [p for p in sys.path if p not in ('', {str(project_root)!r})]; "
                f"sys.path.insert(0, {str(backend_dir)!r}); "
                "import main; "
                "assert main.app.title == 'Chromaflow Audio Engine'"
            ),
        ],
        cwd="/tmp",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"Script import failed: {result.stderr}"
