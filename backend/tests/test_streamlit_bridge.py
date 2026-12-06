"""Check the Cloud component transport against the real workspace API."""

import base64
import json

import pytest

from backend.app.streamlit_bridge import reply
from backend.tests import test_ta

DEMO_PASSWORD = test_ta.DEMO_PASSWORD
client = test_ta.client


def call(workspace, path, method="GET", token=None, **request):
    return reply(workspace.app, {"path": path, "method": method, **request}, token=token)


def sign_in(workspace, user="maya"):
    return call(workspace, "/login", "POST", body=json.dumps({
        "email": f"{user}@demo.example", "password": DEMO_PASSWORD,
    }))


def test_workspace_access_is_session_scoped(client, monkeypatch):
    from backend.app.ta import settings

    monkeypatch.setattr(settings, "ta_secure_cookies", True)
    status, account, token = sign_in(client)
    assert status == 200 and token and account["role"] == "Admin"
    assert token not in json.dumps(account)
    assert call(client, "/me", token=token)[0] == 200
    assert call(client, "/me")[0] == 401
    assert call(client, "/logout", "POST", token) == (204, None, None)
    assert call(client, "/me", token=token)[0] == 401


def test_matching_uses_the_workspace_role_and_returns_evidence(client):
    _, _, admin_token = sign_in(client)
    status, payload, _ = call(client, "/matching/match/J01?k=3", token=admin_token)
    assert status == 200 and len(payload["results"]) == 3
    assert all(row["reason"] and 0 <= row["score"] <= 100 for row in payload["results"])
    assert call(client, "/matching/match/missing", token=admin_token)[0] == 404
    _, _, agency_token = sign_in(client, "agency")
    assert call(client, "/matching/match/J01", token=agency_token)[0] == 403


def test_document_round_trip_preserves_bytes_and_access(client):
    _, _, token = sign_in(client)
    _, data, _ = call(client, "/records/candidates?limit=1", token=token)
    path = f"/records/candidates/{data['items'][0]['id']}/documents"
    content = base64.b64encode(b"R\xc3\xa9sum\xc3\xa9 evidence").decode()
    status, attachment, _ = call(client, path, "POST", token, upload={
        "filename": "resume.txt", "data": content,
    })
    assert status == 201
    download = f"{path}/{attachment['id']}"
    assert call(client, download, token=token)[:2] == (200, {"data": content})
    assert call(client, download)[0] == 401
    assert call(client, path, "POST", token, upload={"filename": "resume.txt", "data": "--"})[0] == 400


@pytest.mark.parametrize("path", [
    "https://example.com/me", "//example.com/me", "/auth/entra", "/integrations/forms",
    "/records/../me", "/records/%2e%2e/me", "/records/candidates#fragment",
])
def test_component_rejects_paths_outside_its_api(client, path):
    assert call(client, path) == (400, {"detail": "Invalid workspace request."}, None)
