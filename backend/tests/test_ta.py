from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from backend.app import ta
from backend.app.ta_data import Session

HEADERS = {"X-TA-Client": "workspace"}
DEMO_PASSWORD = "TA-Platform-demo-2026!"


@pytest.fixture
def client(monkeypatch):
    database = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    previous = Session.kw["bind"]
    Session.configure(bind=database)
    monkeypatch.setattr(ta, "engine", database)
    monkeypatch.setattr(ta.settings, "ta_demo", True)
    try:
        with TestClient(ta.app, headers=HEADERS) as client:
            yield client
    finally:
        Session.configure(bind=previous)
        database.dispose()


def login(client, role="maya"):
    return client.post("/api/ta/login", json={"email": f"{role}@demo.example", "password": DEMO_PASSWORD})


def records(client, kind, **params):
    result = client.get(f"/api/ta/records/{kind}", params=params)
    assert result.status_code == 200, result.text
    return result.json()["items"]


def create(client, kind, title, status, data=None, parent=None, agency=None, code=201):
    response = client.post(f"/api/ta/records/{kind}", json={"title": title, "status": status, "data": data or {},
                           "parent_id": parent, "agency_id": agency})
    assert response.status_code == code, response.text
    return response.json()


def advance(client, row, status, *, data=None, code=200, reason=""):
    response = client.put(f"/api/ta/records/{row['kind']}/{row['id']}", json={
        "title": row["title"], "status": status, "data": data if data is not None else row["data"],
        "parent_id": row["parent_id"], "agency_id": row["agency_id"], "version": row["version"], "reason": reason,
    })
    assert response.status_code == code, response.text
    return response.json()


def test_full_hiring_lifecycle_is_atomic_and_audited(client):
    assert login(client).status_code == 200
    project = records(client, "projects")[0]
    now = date.today().isoformat()
    req = create(client, "requisitions", "Senior Test Engineer", "Open", {"opened": now, "target": now}, project["id"])
    create(client, "candidates", "Taylor Vale", "Sourced", {"email": "taylor@example.test"}, req["id"], code=409)
    uploaded = client.post(f"/api/ta/records/requisitions/{req['id']}/documents",
                           files={"file": ("role.txt", b"Test engineering experience.", "text/plain")})
    assert uploaded.status_code == 201
    req = client.get(f"/api/ta/records/requisitions/{req['id']}").json()
    assert req["status"] == "Active"
    candidate = create(client, "candidates", "Taylor Vale", "Sourced", {"email": "taylor@example.test"}, req["id"])
    create(client, "candidates", "Taylor duplicate", "Sourced", {"email": "TAYLOR@example.test"}, req["id"], code=409)
    advance(client, candidate, "Placed", code=409)
    candidate = advance(client, candidate, "Screening")
    candidate = advance(client, candidate, "Final Select")
    fields = {"offer_date": now, "joining_date": now, "amount": "12345.25"}
    offer = create(client, "offers", candidate["title"], "Released", fields, candidate["id"])
    create(client, "offers", candidate["title"], "Released", fields, candidate["id"], code=409)
    allowed_req_fields = {key: value for key, value in req["data"].items() if key not in {"days_open", "days_to_target", "jd_document"}}
    advance(client, req, "Closed", data=allowed_req_fields, code=409)
    offer = advance(client, offer, "Declined")
    reissue = create(client, "offers", candidate["title"], "Released", fields, candidate["id"])
    accepted = advance(client, reissue, "Accepted")
    advance(client, reissue, "Accepted", code=409)
    joined = advance(client, accepted, "Joined")
    advance(client, joined, "Joined", code=409)
    placement, = records(client, "placements", parent_id=candidate["id"])
    assert placement["data"]["revenue"] == "12345.25"
    history = client.get(f"/api/ta/records/candidates/{candidate['id']}/history").json()
    assert [entry["to"] for entry in history[:2]] == ["Placed", "Joined"]
    assert {row["status"] for row in records(client, "offers", parent_id=candidate["id"])} == {"Declined","Joined"}


def test_project_and_agency_access_are_enforced_by_the_api(client):
    assert client.get("/api/ta/overview").status_code == 401
    login(client)
    reqs = records(client, "requisitions")
    admin_projects = {row["project_id"] for row in reqs}
    login(client, "recruiter")
    visible = records(client, "requisitions")
    assert len({row["project_id"] for row in visible}) == 1
    assert {row["project_id"] for row in visible} < admin_projects
    hidden = next(row for row in reqs if row["project_id"] != visible[0]["project_id"])
    assert client.get(f"/api/ta/records/requisitions/{hidden['id']}").status_code == 404
    assert client.get("/api/ta/users").status_code == 403
    assert client.post("/api/ta/logout").status_code == 204
    assert client.get("/api/ta/me").status_code == 401
    login(client, "agency")
    agency = client.get("/api/ta/agency").json()
    assert agency and all(set(row) == {"name","reference","submitted","status"} for row in agency)
    assert client.get("/api/ta/records/candidates").status_code == 403
    assert client.post("/api/ta/records/candidates", json={"title": "Example", "status": "Sourced"}).status_code == 403


@pytest.mark.parametrize("target,status,code", [(-1,"Open",422),(0,"Active",409),(1,"Open",201),(20,"Active",409)])
def test_requisition_date_and_jd_boundaries(client, target, status, code):
    login(client)
    project = records(client, "projects")[0]
    now = date.today()
    create(client, "requisitions", "Boundary role", status,
           {"opened": now.isoformat(), "target": (now + timedelta(days=target)).isoformat()}, project["id"], code=code)


def test_round_inference_and_read_only_audit(client):
    login(client)
    candidate = records(client, "candidates", status="Sourced")[0]
    for number, status in [(1,"Scheduled"),(2,"Cleared")]:
        create(client, "interviews", f"Round {number}", status,
               {"round": number, "scheduled_at": "2026-08-01T10:00:00Z"}, candidate["id"])
    rounds = records(client, "interviews", parent_id=candidate["id"])
    assert {row["status"] for row in rounds} == {"Cleared"}
    assert client.get("/api/ta/audit").status_code == 200
    assert client.post("/api/ta/audit", json={}).status_code == 405


def test_request_guard_and_explicit_provider_configuration(client, monkeypatch):
    from pydantic import SecretStr

    login(client)
    monkeypatch.setattr(ta.settings, "nvidia_api_key", SecretStr(""))
    candidate = records(client, "candidates", status="Sourced")[0]
    path = f"/api/ta/screen/{candidate['id']}"
    assert client.post(path, headers={"X-TA-Client": ""}, json={}).status_code == 403
    assert client.post(path, json={"resume": "Python and SQL"}).status_code == 503
    assert client.get("/api/ta/integrations/zip/candidates").status_code == 503


def test_overview_pipeline_reconciles_with_active_candidates(client):
    login(client)
    payload = client.get("/api/ta/overview").json()
    assert sum(row["submissions"] for row in payload["series"]) == sum(row["count"] for row in payload["pipeline"])
    assert sum(row["joins"] for row in payload["series"]) == payload["onboarded"]
    assert len(payload["recent"]) <= 5


def test_sharepoint_sync_retries_and_checks_download_integrity(client, monkeypatch):
    import httpx
    from fastapi import HTTPException
    from pydantic import SecretStr

    from backend.app.ta_data import Document, SharePointDocument
    from backend.app.ta_sharepoint import GraphRepository, synchronize

    login(client)
    req = records(client, "requisitions")[0]
    path = f"/api/ta/records/requisitions/{req['id']}/documents"
    contents = b"Required skills: Python and SQL"
    uploaded = client.post(path, files={"file": ("role.txt", contents, "text/plain")})
    assert uploaded.status_code == 201
    key = uploaded.json()["id"]
    monkeypatch.setattr(ta.settings, "ta_entra_tenant", "87c87fd6-51ac-435f-9eae-d88aad4756ea")
    monkeypatch.setattr(ta.settings, "ta_sharepoint_client", "38d0bed3-b503-4dc8-9d9f-57f570187418")
    monkeypatch.setattr(ta.settings, "ta_sharepoint_secret", SecretStr("test-secret"))
    monkeypatch.setattr(ta.settings, "ta_sharepoint_drive", "approved-drive")
    monkeypatch.setattr(ta.settings, "ta_sharepoint_folder", "approved-folder")
    upload_attempts = 0
    download_contents = contents

    def graph(request):
        nonlocal upload_attempts
        if request.url.host == "login.microsoftonline.com":
            return httpx.Response(200, json={"access_token": "test-token"})
        if request.url.host == "tenant.sharepoint.com":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=download_contents)
        assert request.headers["authorization"] == "Bearer test-token"
        if request.method == "PUT":
            assert request.url.path == f"/v1.0/drives/approved-drive/items/approved-folder:/{key}.txt:/content"
            assert request.content == contents
            upload_attempts += 1
            return httpx.Response(502) if upload_attempts == 1 else httpx.Response(201, json={"id": "folder-item"})
        assert request.url.path == "/v1.0/drives/approved-drive/items/folder-item/content"
        return httpx.Response(302, headers={"Location": "https://tenant.sharepoint.com/temporary-download"})

    with httpx.Client(transport=httpx.MockTransport(graph)) as graph_client:
        repository = GraphRepository(graph_client)
        assert synchronize(repository) == (0, 1)
        with Session() as db:
            assert db.get(Document, key).payload == contents
        assert synchronize(repository) == (1, 0)
        assert synchronize(repository) == (0, 0)
        with Session() as db:
            assert db.get(Document, key).payload == b""
            replica = db.get(SharePointDocument, key)
            assert repository.download(replica) == contents
            download_contents = b"Externally modified"
            with pytest.raises(HTTPException) as error:
                repository.download(replica)
            assert error.value.status_code == 502


def test_pdf_resume_text_is_extracted_locally():
    from io import BytesIO

    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from backend.app.ta_data import Document
    from backend.app.ta_extras import document_text

    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=400)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 30 100 Td (Python platform engineer) Tj ET")
    page[NameObject("/Contents")] = content
    output = BytesIO()
    writer.write(output)
    document = Document(filename="resume.pdf", payload=output.getvalue())
    assert "Python platform engineer" in document_text(None, document)
