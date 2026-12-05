"""Authenticated matching endpoints and persistence for reviewer feedback."""
import re
from time import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import JSON, ForeignKey, String, Text, select, update
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.ta_auth import Actor, Db
from backend.app.ta_data import Base, settings, stamp
from backend.app.ta_workflow import lock

from .agent import run_agent
from .provider import MODEL, ProviderUnavailable, parse, request_json
from .retrieval import library, public_resume
from .schemas import (
    AgentInput,
    Filters,
    Method,
    OverrideInput,
    ParseInput,
    RerankOutput,
    SearchMethod,
)

ROLES = {"Admin", "Team Lead", "Recruiter", "Leadership", "Coordinator"}
REVIEWERS = {"Admin", "Team Lead", "Recruiter"}


class Conversation(Base):
    __tablename__ = "matching_conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    actor: Mapped[str] = mapped_column(ForeignKey("ta_accounts.id"), index=True)
    job_id: Mapped[str | None] = mapped_column(String(40))
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    expires: Mapped[int] = mapped_column(index=True)
    version: Mapped[int] = mapped_column(default=1)


class Override(Base):
    __tablename__ = "matching_overrides"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(ForeignKey("ta_accounts.id"), index=True)
    candidate_id: Mapped[str] = mapped_column(String(40), index=True)
    job_id: Mapped[str] = mapped_column(String(40), index=True)
    old_score: Mapped[int]
    new_score: Mapped[int]
    reason: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(40), default=stamp)


def accessible(actor: Actor):
    if not settings.ta_demo:
        raise HTTPException(404, "Matching is available in demo mode.")
    if actor.role not in ROLES:
        raise HTTPException(403, "Matching is outside your role.")


router = APIRouter(prefix="/api/ta/matching", dependencies=[Depends(accessible)])


def lookup(key: str, items: dict, label: str):
    if key not in items:
        raise HTTPException(404, f"{label} not found in the synthetic library.")
    return items[key]


@router.get("/health")
def health():
    catalog = library()
    return {"status": "ok", "dataset": "synthetic", "resumes": len(catalog.rows),
            "jobs": len(catalog.jobs), "encoder": catalog.encoder.engine, "model": MODEL,
            "provider_ready": bool(settings.nvidia_api_key.get_secret_value())}


@router.get("/jobs")
def jobs(q: str = Query("", max_length=800), k: int = Query(40, ge=1, le=40)):
    return [row.model_dump() for row in library().search_jobs(q, k)]


@router.post("/parse")
def parse_document(request: ParseInput):
    emails = re.findall(r"[\w.+-]+@([\w.-]+\.[a-zA-Z]{2,})", request.text)
    if any(not address.casefold().endswith(".test") for address in emails):
        raise HTTPException(422, "Use fictional documents with .test email addresses.")
    try:
        result = parse(request.kind, request.text)
    except ProviderUnavailable as error:
        raise HTTPException(503, str(error)) from error
    return {"model": MODEL, "profile": result.model_dump()}


@router.get("/search")
def search(q: str = Query("", max_length=800), k: int = Query(12, ge=1, le=50), method: SearchMethod = "hybrid",
           location: str | None = Query(None, max_length=160), minimum_years: float | None = Query(None, ge=0, le=60),
           skills: Annotated[list[str] | None, Query(max_length=12)] = None):
    try:
        filters = Filters(location=location, minimum_years=minimum_years, skills=skills or [])
    except ValidationError as error:
        raise HTTPException(422, "Choose valid location and skill filters.") from error
    rows = library().retrieve(q, k, method, filters)
    return {"method": method, "results": [public_resume(row) for row in rows]}


def model_rerank(job, items: list[dict]) -> list[dict]:
    data = {"job": job.profile.model_dump(exclude={"location", "education"}), "profiles": [
        {key: item["candidate"][key] for key in ("id", "prior_roles", "skills", "years")} for item in items]}
    result = request_json("rerank-v1", data, RerankOutput)
    scores = {entry.id: entry.score for entry in result.items}
    if set(scores) != {entry["candidate"]["id"] for entry in items} or len(result.items) != len(items):
        raise ProviderUnavailable("NVIDIA did not return one score per candidate.")
    for item in items:
        item["model_score"] = scores[item["candidate"]["id"]]
        item["evidence_score"] = item["score"]
        item["score"] = round(0.7 * item["score"] + 0.3 * item["model_score"])
    return sorted(items, key=lambda item: -item["score"])


@router.get("/match/{job_id}")
def match(job_id: str, db: Db, actor: Actor, k: int = Query(12, ge=1, le=30),
          method: Method = "evidence", rerank: bool = False):
    catalog = library()
    job = lookup(job_id, catalog.jobs, "Job")
    items = catalog.matches(job, 30 if rerank else k, "hybrid" if rerank else method, Filters())
    source, notice = method, None
    if rerank:
        try:
            items, source = model_rerank(job, items), "nvidia"
        except ProviderUnavailable as error:
            items.sort(key=lambda item: -item["score"])
            source, notice = "evidence", str(error)
    feedback = db.scalars(select(Override).where(Override.job_id == job.id, Override.actor == actor.id)
                          .order_by(Override.id))
    latest = {row.candidate_id: row for row in feedback}
    for item in items:
        row = latest.get(item["candidate"]["id"])
        if row:
            item["override"] = override_view(row)
    return {"job": job.model_dump(), "method": source, "results": items[:k], "notice": notice}


@router.post("/agent")
def agent(request: AgentInput, db: Db, actor: Actor):
    now = int(time())
    actor_id = actor.id
    memory = db.get(Conversation, request.conversation_id) if request.conversation_id else None
    if request.conversation_id and (memory is None or memory.actor != actor_id or memory.expires <= now):
        raise HTTPException(404, "Conversation expired or is unavailable.")
    identifier = request.conversation_id or uuid4().hex
    job_id = request.job_id or (memory.job_id if memory else None)
    if job_id:
        lookup(job_id, library().jobs, "Job")
    previous = Filters.model_validate(memory.filters) if memory and memory.job_id == job_id else Filters()
    version = memory.version if memory else None
    db.rollback()
    result = run_agent(library(), request, previous, job_id)
    if version is None:
        db.add(Conversation(id=identifier, actor=actor_id, job_id=job_id, filters=result["filters"],
                            expires=now + 3600))
    else:
        saved = db.execute(update(Conversation).where(Conversation.id == identifier, Conversation.version == version)
                           .values(filters=result["filters"], job_id=job_id, expires=now + 3600, version=version + 1))
        if not saved.rowcount:
            raise HTTPException(409, "The conversation changed. Retry the follow-up.")
    db.commit()
    return {"conversation_id": identifier, **result}


def override_view(row: Override) -> dict:
    return {"id": row.id, "candidate_id": row.candidate_id, "job_id": row.job_id,
            "old_score": row.old_score, "new_score": row.new_score, "reason": row.reason, "created_at": row.created_at}


@router.post("/overrides", status_code=201)
def add_override(request: OverrideInput, db: Db, actor: Actor):
    if actor.role not in REVIEWERS:
        raise HTTPException(403, "Score overrides require recruiter access.")
    catalog = library()
    job = lookup(request.job_id, catalog.jobs, "Job")
    resume = lookup(request.candidate_id, catalog.resumes, "Candidate")
    lock(db)
    previous = db.scalar(select(Override).where(Override.job_id == job.id, Override.candidate_id == resume.id,
                                               Override.actor == actor.id).order_by(Override.id.desc()).limit(1))
    old_score = previous.new_score if previous else catalog.explain(job, resume)["score"]
    row = Override(actor=actor.id, job_id=job.id, candidate_id=resume.id, old_score=old_score,
                   new_score=request.score, reason=request.reason)
    db.add(row)
    db.commit()
    return override_view(row)


@router.get("/overrides")
def overrides(db: Db, actor: Actor):
    rows = db.scalars(select(Override).where(Override.actor == actor.id).order_by(Override.id.desc()).limit(100))
    return [override_view(row) for row in rows]


@router.get("/duplicates")
def duplicates():
    return library().duplicates()
