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
