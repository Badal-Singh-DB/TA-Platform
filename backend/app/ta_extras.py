import io
import re
from pathlib import Path
from secrets import compare_digest
from typing import Annotated
from urllib.parse import quote
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, File, Header, HTTPException, Query, Response, UploadFile
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select

from .ta_ai import ScreeningInput, screen
from .ta_auth import Actor, Db, commit, digest, require_admin
from .ta_data import Account, Audit, Document, Outbox, Record, RecordInput, settings
from .ta_sharepoint import MAX_DOCUMENT_BYTES, fetch_payload
from .ta_workflow import WRITE, change, lock, lookup, reference, save, scoped_record

router = APIRouter(prefix="/api/ta")
DOCUMENT_KINDS = {"requisitions", "candidates", "agencies", "templates"}
DOCUMENT_ROLES = {"Admin", "Team Lead", "Recruiter", "Coordinator"}


def document_record(db, actor, kind, identifier):
    if kind not in DOCUMENT_KINDS or actor.role not in DOCUMENT_ROLES:
        raise HTTPException(403, "Documents are outside your role.")
    return scoped_record(db, actor, kind, identifier)


def require_assigned_recruiter(db, actor, candidate):
    if actor.role == "Recruiter":
        req = lookup(db, "requisitions", candidate.parent_id)
        if req.data["recruiter"] not in {"", actor.email}:
            raise HTTPException(403, "This requisition is assigned to another recruiter.")


@router.get("/records/{kind}/{identifier}/documents")
def documents(kind: str, identifier: str, db: Db, actor: Actor):
    item = document_record(db, actor, kind, identifier)
    return [dict(row._mapping) for row in db.execute(
        select(Document.id, Document.filename, Document.created_at).where(Document.record_id == item.id)
        .order_by(Document.created_at.desc())).all()]


@router.post("/records/{kind}/{identifier}/documents", status_code=201)
def upload(kind: str, identifier: str, file: Annotated[UploadFile, File()], db: Db, actor: Actor):
    if kind not in WRITE.get(actor.role, set()):
        raise HTTPException(403, "Your role cannot attach documents here.")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    extension = Path(filename).suffix.lower()
    if extension not in {".pdf", ".docx", ".txt"} or len(filename) > 180 or re.search(r"[\x00-\x1f]", filename):
        raise HTTPException(422, "Choose a PDF, DOCX, or text file.")
    limit = MAX_DOCUMENT_BYTES
    payload = file.file.read(limit + 1)
    if len(payload) > limit:
        raise HTTPException(413, "Attachments may be up to 8 MB.")
    if (not payload or (extension == ".pdf" and not payload.startswith(b"%PDF-"))
            or (extension == ".docx" and not payload.startswith(b"PK\x03\x04"))):
        raise HTTPException(422, "The document does not match its extension.")
    lock(db)
    record = document_record(db, actor, kind, identifier)
    if kind == "candidates":
        require_assigned_recruiter(db, actor, record)
    doc = Document(record_id=record.id, filename=filename, payload=payload)
    db.add(doc)
    db.flush()
    if kind == "requisitions":
        if extension != ".pdf" and not document_text(db, doc).strip():
            raise HTTPException(422, "The job description contains no text.")
        change(db, record, actor, "Active" if record.status == "Open" else record.status,
               {**record.data, "jd_document": doc.id}, action="attach")
    else:
        change(db, record, actor, record.status, action="attach")
    commit(db)
    return {"id": doc.id, "filename": doc.filename}


@router.get("/records/{kind}/{identifier}/documents/{document_id}")
def download(kind: str, identifier: str, document_id: str, db: Db, actor: Actor):
    item = document_record(db, actor, kind, identifier)
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.record_id == item.id))
    if not doc:
        raise HTTPException(404, "Document not found.")
    return Response(fetch_payload(db, doc), media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename, safe='')}"})


def document_text(db, doc):
    extension = Path(doc.filename).suffix.lower()
    try:
        if extension == ".txt":
            return fetch_payload(db, doc).decode("utf-8-sig")[:20000]
        if extension == ".docx":
            with ZipFile(io.BytesIO(fetch_payload(db, doc))) as archive:
                item = archive.getinfo("word/document.xml")
                if item.file_size > 2 * 1024 * 1024:
                    raise ValueError("Oversized document")
                xml = archive.read(item)
                if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", xml, re.IGNORECASE):
                    raise ValueError("Unsupported XML")
                return " ".join(node.text or "" for node in ElementTree.fromstring(xml).iter("{*}t"))[:20000]
        if extension == ".pdf":
            reader = PdfReader(io.BytesIO(fetch_payload(db, doc)))
            if reader.is_encrypted or len(reader.pages) > 35:
                raise ValueError("Unsupported PDF")
            chunks = []
            remaining = 20000
            for page in reader.pages:
                extracted = page.extract_text()[:remaining]
                chunks.append(extracted)
                remaining -= len(extracted) + 1
                if remaining <= 0:
                    break
            return "\n".join(chunks)
    except (BadZipFile, KeyError, ElementTree.ParseError, ValueError, PdfReadError) as error:
        raise HTTPException(422, "Could not extract document text. Paste it into the record.") from error
    return ""


@router.post("/screen/{identifier}")
def screening(identifier: str, payload: ScreeningInput, db: Db, actor: Actor):
    if "candidates" not in WRITE.get(actor.role, set()):
        raise HTTPException(403, "Screening requires recruiter access.")
    candidate = scoped_record(db, actor, "candidates", identifier)
    require_assigned_recruiter(db, actor, candidate)
    requisition = lookup(db, "requisitions", candidate.parent_id)
    resume = payload.resume or candidate.data["resume"]
    jd = payload.jd or requisition.data["jd"]
    for record_id, fill in ((candidate.id, "resume"), (requisition.id, "jd")):
        if (resume if fill == "resume" else jd):
            continue
        doc = db.scalar(select(Document).where(Document.record_id == record_id)
                        .order_by(Document.created_at.desc(), Document.id.desc()).limit(1))
        if doc and fill == "resume":
            resume = document_text(db, doc)
        if doc and fill == "jd":
            jd = document_text(db, doc)
    if not resume.strip() and not jd.strip():
        raise HTTPException(422, "Add resume or job description text before screening.")
    version = candidate.version
    db.rollback()
    result = screen(resume, jd)
    lock(db)
    candidate = scoped_record(db, actor, "candidates", identifier)
    if candidate.version != version:
        raise HTTPException(409, "The candidate changed during screening. Run screening again.")
    change(db, candidate, actor, candidate.status, {**candidate.data, "ai_review": result}, action="screen")
    commit(db)
    return result


def service_token(supplied, configured):
    if not configured:
        raise HTTPException(503, "This integration is not configured.")
    if len(supplied) > 1024 or not compare_digest(digest(supplied), digest(f"Bearer {configured}")):
        raise HTTPException(401, "Integration credentials are invalid.")


@router.post("/integrations/forms", status_code=201)
def forms(payload: RecordInput, db: Db, authorization: Annotated[str, Header()] = ""):
    service_token(authorization, settings.ta_forms_token.get_secret_value())
    if payload.status != "Sourced" or not payload.agency_id:
        raise HTTPException(422, "Agency submissions must enter sourcing with an agency.")
    lock(db)
    actor = Account(email="forms@integration.invalid", name="Microsoft Forms", role="Agency")
    record = save(db, actor, "candidates", payload, agency_ingress=True)
    commit(db)
    return {"reference": reference(record), "status": "Received"}


@router.get("/integrations/zip/{kind}")
def zip_records(kind: str, db: Db, authorization: Annotated[str, Header()] = "",
                project_id: str | None = None, status: str | None = None, sort: str = "updated_at",
                offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=250)):
    service_token(authorization, settings.ta_zip_token.get_secret_value())
    if kind not in {"requisitions", "candidates", "offers"}:
        raise HTTPException(404, "Unknown ZIP feed.")
    if sort not in {"updated_at", "title", "status"}:
        raise HTTPException(422, "Sort by updated_at, title, or status.")
    statement = select(Record).where(Record.kind == kind, Record.parent_id.is_not(None))
    if project_id:
        statement = statement.where(Record.project_id == project_id)
    if status:
        statement = statement.where(Record.status == status)
    rows = db.scalars(statement.order_by(getattr(Record, sort), Record.id).offset(offset).limit(limit + 1)).all()
    return {"items": [{"id": r.id, "reference": reference(r),
                       "title": r.title if kind == "requisitions" else reference(r),
                       "status": r.status, "project_id": r.project_id, "parent_id": r.parent_id,
                       "updated_at": r.updated_at} for r in rows[:limit]],
            "next_offset": offset + limit if len(rows) > limit else None}


@router.get("/audit")
def audit(db: Db, actor: Actor, offset: int = Query(0, ge=0)):
    if actor.role not in {"Admin", "Team Lead"}:
        raise HTTPException(403, "Audit history requires manager access.")
    statement = select(Audit, Record).join(Record, Audit.record_id == Record.id)
    if actor.role == "Team Lead":
        statement = statement.where(Record.project_id.in_(actor.project_ids))
    rows = db.execute(statement.order_by(Audit.id.desc()).offset(offset).limit(31)).all()
    return {"more": len(rows) > 30, "items": [{"at": a.occurred_at, "actor": a.actor, "action": a.action,
            "from": a.previous, "to": a.current, "reason": a.reason, "record": reference(r),
            "title": r.title} for a, r in rows[:30]]}


@router.get("/notifications")
def notifications(db: Db, actor: Actor):
    require_admin(actor)
    return [{"id": row.id, "event": row.event, "created_at": row.created_at, "delivered_at": row.delivered_at}
            for row in db.scalars(select(Outbox).order_by(Outbox.created_at.desc()).limit(100))]

