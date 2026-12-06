from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text

from backend.matching.api import REVIEWERS as MATCHING_REVIEWERS
from backend.matching.api import ROLES as MATCHING_ROLES, router as matching

from .ta_auth import Actor, Db, commit, entra_enabled, external_url, router as auth
from .ta_data import SCHEMAS, Account, Audit, Base, Record, RecordInput, Session, engine, settings
from .ta_demo import seed
from .ta_extras import router as extras
from .ta_reports import agency_dashboard, report
from .ta_workflow import VIEW, WRITE, can_view_statement, lock, password_hash, save, scoped_record, serialize

BUILD = Path(__file__).resolve().parents[2] / "frontend" / "dist"
REPORTING = {"Admin", "Team Lead", "Leadership", "Finance"}


def initialize_workspace():
    if not settings.ta_demo and (not settings.ta_secure_cookies or not settings.ta_database_url.startswith("postgresql")):
        raise RuntimeError("Production requires PostgreSQL and secure cookies.")
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        db.execute(text("INSERT INTO ta_write_lock (id, revision) VALUES (1, 0) ON CONFLICT (id) DO NOTHING"))
        lock(db)
        if not db.scalar(select(Account.id).limit(1)):
            if settings.ta_demo:
                seed(db)
            else:
                password = settings.ta_admin_password.get_secret_value()
                subject = settings.ta_admin_entra_subject
                if not settings.ta_admin_email or (len(password) < 12 and not (entra_enabled() and subject)):
                    raise RuntimeError("Configure the initial administrator.")
                db.add(Account(email=settings.ta_admin_email.lower(), name="Workspace Admin", role="Admin",
                               password=password_hash(password) if password else "", entra_subject=subject or None))


@asynccontextmanager
async def lifespan(_):
    initialize_workspace()
    yield


app = FastAPI(title="TA Platform", lifespan=lifespan, docs_url=None, openapi_url=None)
app.include_router(auth)
app.include_router(extras)
app.include_router(matching)


@app.middleware("http")
async def protections(request: Request, next_call):
    path = request.url.path
    if (request.method not in {"GET", "HEAD", "OPTIONS"} and path.startswith("/api/ta/")
            and path != "/api/ta/integrations/forms" and request.headers.get("x-ta-client") != "workspace"):
        return JSONResponse({"detail": "Workspace request header is required."}, status_code=403)
    response = await next_call(request)
    if path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src https://app.powerbi.com"
    )
    return response


@app.get("/api/ta/health")
def health(db: Db):
    db.execute(select(1))
    return {"status": "ok", "service": "ta-platform"}


@app.get("/api/ta/access")
def access(actor: Actor):
    return {"view": sorted(VIEW[actor.role]), "write": sorted(WRITE.get(actor.role, set())),
            "reporting": actor.role in REPORTING, "audit": actor.role in {"Admin", "Team Lead"},
            "nvidia": bool(settings.nvidia_api_key.get_secret_value()),
            "matching": settings.ta_demo and actor.role in MATCHING_ROLES,
            "matching_review": settings.ta_demo and actor.role in MATCHING_REVIEWERS,
            "forms_url": external_url(settings.ta_agency_forms_url) if actor.role == "Agency" else None,
            "power_bi": external_url(settings.ta_power_bi_url, "app.powerbi.com") if actor.role in REPORTING else None}


@app.get("/api/ta/agency")
def agency(db: Db, actor: Actor):
    if actor.role != "Agency":
        raise HTTPException(403, "Agency access is required.")
    return agency_dashboard(db, actor)


@app.get("/api/ta/overview")
def overview(db: Db, actor: Actor, project_id: str | None = None, start: date | None = None,
             end: date | None = None, client_id: str | None = None, recruiter: str | None = None,
             agency_id: str | None = None):
    if actor.role == "Agency":
        raise HTTPException(403, "Open the agency submissions dashboard.")
    if start and (end or date.today()) < start:
        raise HTTPException(422, "The reporting end date must follow the start date.")
    return report(db, actor, project_id, start, end, client_id, recruiter, agency_id)


@app.get("/api/ta/records/{kind}")
def records(kind: str, db: Db, actor: Actor, q: str = Query("", max_length=150), status: str = "",
            project_id: str | None = None, parent_id: str | None = None,
            offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=250)):
    if kind not in SCHEMAS:
        raise HTTPException(404, "Unknown workspace area.")
    statement = can_view_statement(db, actor, kind)
    if q.strip():
        term = q.strip()
        match = Record.title.icontains(term, autoescape=True)
        if actor.role in {"Finance", "Leadership"} and kind in {"offers", "placements"}:
            match = Record.id.icontains(term.lower().removeprefix("plc-").removeprefix("ofr-"), autoescape=True)
        elif kind == "candidates":
            match |= Record.data["summary"].as_string().icontains(term, autoescape=True)
        statement = statement.where(match)
    if status:
        statement = statement.where(Record.status == status)
    if project_id:
        statement = statement.where(Record.project_id == project_id)
    if parent_id:
        statement = statement.where(Record.parent_id == parent_id)
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    rows = db.scalars(statement.order_by(Record.updated_at.desc(), Record.id.desc()).offset(offset).limit(limit))
    return {"items": [serialize(db, item, actor) for item in rows], "total": total}


@app.get("/api/ta/records/{kind}/{identifier}")
def read_record(kind: str, identifier: str, db: Db, actor: Actor):
    return serialize(db, scoped_record(db, actor, kind, identifier), actor)


@app.post("/api/ta/records/{kind}", status_code=201)
def create_record(kind: str, payload: RecordInput, db: Db, actor: Actor):
    if kind not in SCHEMAS:
        raise HTTPException(404, "Unknown workspace area.")
    lock(db)
    record = save(db, actor, kind, payload)
    commit(db)
    return serialize(db, record, actor)


@app.put("/api/ta/records/{kind}/{identifier}")
def update_record(kind: str, identifier: str, payload: RecordInput, db: Db, actor: Actor):
    lock(db)
    current = scoped_record(db, actor, kind, identifier)
    record = save(db, actor, kind, payload, current)
    commit(db)
    return serialize(db, record, actor)


@app.get("/api/ta/records/{kind}/{identifier}/history")
def history(kind: str, identifier: str, db: Db, actor: Actor):
    if actor.role not in {"Admin", "Team Lead"}:
        raise HTTPException(403, "Audit history requires manager access.")
    item = scoped_record(db, actor, kind, identifier)
    return [{"at": a.occurred_at, "actor": a.actor, "action": a.action, "from": a.previous,
             "to": a.current, "reason": a.reason}
            for a in db.scalars(select(Audit).where(Audit.record_id == item.id).order_by(Audit.id.desc()))]


app.mount("/assets", StaticFiles(directory=BUILD / "assets", check_dir=False), name="assets")


@app.get("/")
def index():
    if not (BUILD / "index.html").is_file():
        raise HTTPException(503, "Build the frontend using npm --prefix frontend run build.")
    return FileResponse(BUILD / "index.html", headers={"Cache-Control": "no-cache"})

