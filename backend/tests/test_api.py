from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_and_content_listing() -> None:
    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        response = client.get("/api/content")
        assert response.status_code == 200
        assert isinstance(response.json(), list)


def test_content_validation_rejects_empty_title() -> None:
    with TestClient(app) as client:
        response = client.post("/api/content", json={"title": "", "slug": "empty-title"})
        assert response.status_code == 422
