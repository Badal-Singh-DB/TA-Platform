from string import ascii_letters

from fastapi.testclient import TestClient

from backend.app.main import app


def test_search_handles_unicode_and_whitespace() -> None:
    with TestClient(app) as client:
        response = client.get("/api/content", params={"search": "  ✦  "})
        assert response.status_code == 200
        assert isinstance(response.json(), list)


def test_title_length_boundary_is_enforced() -> None:
    with TestClient(app) as client:
        valid = client.post("/api/content", json={"title": "A", "slug": "boundary-a"})
        invalid = client.post("/api/content", json={"title": "x" * 181, "slug": "boundary-b"})
        assert valid.status_code == 201
        assert invalid.status_code == 422


def test_duplicate_slug_returns_conflict() -> None:
    with TestClient(app) as client:
        first = client.post("/api/content", json={"title": "First", "slug": "same-slug"})
        second = client.post("/api/content", json={"title": "Second", "slug": "same-slug"})
        assert first.status_code == 201
        assert second.status_code == 409


def test_missing_nvidia_key_returns_explicit_service_error() -> None:
    with TestClient(app) as client:
        response = client.post("/api/ai/draft", json={"brief": "A story about a new collection."})
        assert response.status_code == 503
        assert "NVIDIA_API_KEY" in response.json()["detail"]


def test_published_update_is_idempotent() -> None:
    with TestClient(app) as client:
        created = client.post("/api/content", json={"title": "Repeatable", "slug": "repeatable"})
        content_id = created.json()["id"]
        first = client.patch(f"/api/content/{content_id}", json={"status": "Published"}).json()
        second = client.patch(f"/api/content/{content_id}", json={"status": "Published"}).json()
        assert first["status"] == second["status"] == "Published"
        assert second["published_at"] == first["published_at"]


def test_ascii_slug_search_invariant() -> None:
    with TestClient(app) as client:
        for letter in ascii_letters[:5]:
            slug = f"property-{letter.lower()}"
            response = client.post("/api/content", json={"title": letter, "slug": slug})
            assert response.status_code == 201
            found = client.get("/api/content", params={"search": letter})
            assert any(item["slug"] == slug for item in found.json())
