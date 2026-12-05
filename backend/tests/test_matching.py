"""Contract tests for the synthetic workbench."""
import json

import pytest

from backend.matching import api
from backend.matching.agent import Decision, run_agent
from backend.matching.provider import ProviderUnavailable, parse
from backend.matching.retrieval import library
from backend.matching.schemas import AgentInput, Filters
from backend.tests import test_ta

PREFIX = "/api/ta/matching"
client = test_ta.client
login = test_ta.login


def test_retrieval_catalog_scope_and_explanations(client):
    assert client.get(PREFIX + "/health").status_code == 401
    assert login(client).is_success
    health = client.get(PREFIX + "/health").json()
    assert (health["resumes"], health["jobs"]) == (300, 40)
    assert len(client.get(PREFIX + "/jobs").json()) == 40
    jobs = client.get(PREFIX + "/jobs", params={"q": "Kubernetes Terraform cloud platform", "k": 3}).json()
    assert len(jobs) == 3 and any("Platform Engineer" in job["profile"]["title"] for job in jobs)
    for method in ("bm25", "dense", "hybrid"):
        data = client.get(PREFIX + "/search", params={"q": "Python", "location": "Pune",
                                                     "skills": "Python", "method": method, "k": 5})
        assert data.is_success
        rows = data.json()["results"]
        assert 1 <= len(rows) <= 5
        assert all(row["location"] == "Pune" and "email" not in row for row in rows)
    match = client.get(PREFIX + "/match/J01").json()
    assert match["results"]
    for row in match["results"]:
        assert 0 <= row["score"] <= 100
        assert 0 <= row["confidence"] <= 1
        assert row["reason"] and isinstance(row["missing_skills"], list)
    assert client.get(PREFIX + "/match/unknown").status_code == 404
    assert client.get(PREFIX + "/search?k=51").status_code == 422
    assert login(client, "agency").is_success
    assert client.get(PREFIX + "/search").status_code == 403


def test_agent_memory_is_scoped_and_preserves_filters(client):
    assert login(client).is_success
    first = client.post(PREFIX + "/agent", json={"message": "Find Python candidates", "job_id": "J01",
                                                "use_llm": False})
    assert first.is_success
    data = first.json()
    followup = {"message": "Only those in Pune", "conversation_id": data["conversation_id"], "use_llm": False}
    result = client.post(PREFIX + "/agent", json=followup).json()
    assert result["job_id"] == "J01"
    assert result["filters"]["skills"] == ["python"]
    assert result["filters"]["location"] == "Pune"
    assert result["rows"]
    assert all(row["candidate"]["location"] == "Pune" for row in result["rows"])
    assert login(client, "recruiter").is_success
    assert client.post(PREFIX + "/agent", json=followup).status_code == 404


def test_agent_tool_calls_are_bounded_and_fall_back():
    calls = []

    def decide(prompt, payload, schema):
        calls.append(prompt)
        return Decision(name="search_candidates", arguments={"filters": {"location": "Pune"}})

    result = run_agent(library(), AgentInput(message="Only those in Pune"), Filters(), "J01", decide)
    assert len(calls) == len(result["calls"]) == 6
    assert result["mode"] == "agent"

    def broken(prompt, payload, schema):
        raise ProviderUnavailable("Unavailable")

    result = run_agent(library(), AgentInput(message="Only those in Pune"), Filters(), "J01", broken)
    assert result["mode"] == "structured" and result["rows"]


def test_score_overrides_are_append_only_and_per_reviewer(client):
    assert login(client).is_success
    first = client.get(PREFIX + "/match/J01").json()["results"][0]
    key = first["candidate"]["id"]
    values = {"candidate_id": key, "job_id": "J01", "score": 75, "reason": "Reviewed practical evidence"}
    result = client.post(PREFIX + "/overrides", json=values)
    assert result.status_code == 201
    assert result.json()["old_score"] == first["score"]
    result = client.post(PREFIX + "/overrides", json={**values, "score": 82})
    assert result.json()["old_score"] == 75
    assert client.post(PREFIX + "/overrides", json={**values, "score": 101}).status_code == 422
    assert [row["new_score"] for row in client.get(PREFIX + "/overrides").json()] == [82, 75]
    updated = client.get(PREFIX + "/match/J01").json()["results"][0]
    assert updated["override"]["new_score"] == 82
    assert login(client, "recruiter").is_success
    assert client.get(PREFIX + "/overrides").json() == []


def test_parsing_retry_and_http_contract(client, monkeypatch):
    expected = library().rows[0].profile
    attempts = []

    def model(prompt, payload, schema):
        attempts.append(payload.copy())
        return json.dumps(expected.model_dump()) if len(attempts) == 3 else '{"skills": 42}'

    assert parse("resume", "Fictional sample", model) == expected
    assert len(attempts) == 3 and "validation_feedback" in attempts[2]
    with pytest.raises(ProviderUnavailable):
        parse("resume", "Fictional sample", lambda *_: "invalid")
    monkeypatch.setattr(api, "parse", lambda *_: expected)
    assert login(client).is_success
    good = client.post(PREFIX + "/parse", json={"kind": "resume", "text": "Fictional example"})
    assert good.json()["profile"] == expected.model_dump()
    bad = client.post(PREFIX + "/parse", json={"kind": "resume", "text": "person@company.com"})
    assert bad.status_code == 422


def test_duplicates_and_rerank_fallback(client, monkeypatch):
    assert login(client).is_success
    data = client.get(PREFIX + "/duplicates").json()
    assert len(data) == 15
    assert all(0.85 <= row["similarity"] <= 1 for row in data)

    def unavailable(*args):
        raise ProviderUnavailable("Unavailable")

    monkeypatch.setattr(api, "request_json", unavailable)
    result = client.get(PREFIX + "/match/J01?rerank=true").json()
    assert result["method"] == "evidence"
    assert result["notice"] == "Unavailable"
    assert [row["score"] for row in result["results"]] == sorted(
        (row["score"] for row in result["results"]), reverse=True)
