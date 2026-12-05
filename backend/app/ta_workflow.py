"""Record access and atomic hiring transitions."""

from datetime import date, timedelta
from hashlib import scrypt
from hmac import compare_digest
from secrets import token_hex

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_, select, update

from .ta_data import (ACTIVE_OFFERS, PARENT, PREFIX, SCHEMAS, Account, Audit, Outbox,
                      Record, RecordInput, WriteLock, settings, stamp)

VIEW = {
    "Admin": set(SCHEMAS),
    "Team Lead": set(SCHEMAS) - {"agencies"},
    "Recruiter": set(SCHEMAS) - {"agencies", "resources", "placements", "templates"},
    "Coordinator": {"clients", "projects", "requisitions", "candidates", "interviews"},
    "Leadership": {"projects", "requisitions", "placements", "resources"},
    "Finance": {"clients", "projects", "requisitions", "offers", "placements", "agencies"},
    "Agency": set(),
}
WRITE = {
    "Admin": set(SCHEMAS) - {"placements"},
    "Team Lead": {"requisitions", "candidates", "interviews", "offers", "resources"},
    "Recruiter": {"candidates", "interviews"},
    "Coordinator": {"interviews"},
}
FINANCE_FIELDS = {
    "offers": {"offer_date", "joining_date", "amount"},
    "placements": {"joined", "revenue"},
}
RESTRICTED_FIELDS = {"fee", "payment_process", "amount", "revenue", "commission", "payment_terms"}
CANDIDATE_STEPS = {
    "Sourced": {"Screening", "Interview Rounds", "On Hold", "Rejected"},
    "Screening": {"Interview Rounds", "Final Select", "On Hold", "Rejected"},
    "Interview Rounds": {"Final Select", "On Hold", "Rejected"},
    "Final Select": {"On Hold", "Rejected"},
    "Offered": set(),
    "On Hold": {"Sourced", "Screening", "Interview Rounds", "Rejected"},
    "Rejected": set(), "Joined": set(), "Placed": set(),
}
OFFER_STEPS = {
    "Released": {"Awaiting Response", "Accepted", "Declined", "Lapsed"},
    "Awaiting Response": {"Accepted", "Declined", "Lapsed"},
    "Accepted": {"Joined", "Declined", "Lapsed"},
    "Declined": set(), "Lapsed": set(), "Joined": set(),
}
SOURCEABLE = {"Active"}


def password_hash(password, salt=None):
    salt = salt or token_hex(16)
    hashed = scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1)
    return f"{salt}:{hashed.hex()}"


def password_matches(password, stored):
    dummy = "0" * 32 + ":" + "0" * 128
    expected = stored or dummy
    return compare_digest(password_hash(password, expected.split(":")[0]), expected)


def lock(db):
    db.execute(update(WriteLock).where(WriteLock.id == 1).values(revision=WriteLock.revision + 1))


def reference(record):
    return f"{PREFIX[record.kind]}-{record.id[:8].upper()}"


def account_data(user):
    return {key: getattr(user, key) for key in (
        "id", "email", "name", "role", "project_ids", "agency_id", "active", "entra_subject"
    )}


def can_view_statement(db, actor, kind):
    if kind not in VIEW[actor.role]:
        raise HTTPException(403, "This area is outside your role.")
    query = select(Record).where(Record.kind == kind)
    if actor.role in {"Admin", "Leadership", "Finance"}:
        return query
    if kind == "projects":
        return query.where(Record.id.in_(actor.project_ids))
    if kind in {"clients", "templates"}:
        parents = select(Record.parent_id).where(Record.id.in_(actor.project_ids))
        key = Record.id if kind == "clients" else Record.parent_id
        return query.where(key.in_(parents))
    return query.where(Record.project_id.in_(actor.project_ids))


def scoped_record(db, actor, kind, identifier):
    record = db.scalar(can_view_statement(db, actor, kind).where(Record.id == identifier))
    if record is None:
        raise HTTPException(404, "Record not found.")
    return record


def serialize(db, record, actor):
    data = dict(record.data)
    title = record.title
    parent = db.get(Record, record.parent_id) if record.parent_id else None
    parent_title = parent.title if parent else None
    agency = db.get(Record, record.agency_id) if record.agency_id else None
    project = db.get(Record, record.project_id) if record.project_id else None
    if actor.role in {"Finance", "Leadership"} and record.kind in FINANCE_FIELDS:
        title = reference(record)
        parent_title = None
        data = {key: value for key, value in data.items() if key in FINANCE_FIELDS[record.kind]}
        if actor.role == "Leadership":
            data.pop("amount", None)
    elif actor.role in {"Recruiter", "Coordinator"}:
        data = {key: value for key, value in data.items() if key not in RESTRICTED_FIELDS}
    if record.kind == "requisitions":
        today = date.today()
        end = date.fromisoformat(data["closed_on"]) if data.get("closed_on") else today
        data["days_open"] = max(0, (end - date.fromisoformat(data["opened"])).days)
        data["days_to_target"] = (date.fromisoformat(data["target"]) - today).days
    result = {
        "id": record.id, "reference": reference(record), "title": title, "status": record.status,
        "kind": record.kind, "data": data, "parent_id": record.parent_id, "parent_title": parent_title,
        "project_id": record.project_id, "project": project.title if project else None,
        "agency_id": record.agency_id, "agency": agency.title if agency else None,
        "created_at": record.created_at, "updated_at": record.updated_at, "version": record.version,
    }
    if actor.role in {"Admin", "Team Lead"}:
        result.update(created_by=record.created_by, updated_by=record.updated_by)
    return result


def change(db, record, actor, status, data=None, reason="", action="stage"):
    previous = record.status
    record.status = status
    if data is not None:
        record.data = data
    record.updated_by = actor.email
    record.updated_at = stamp()
    record.version += 1
    db.add(Audit(record_id=record.id, actor=actor.email, action=action,
                 previous=previous, current=status, reason=reason))


def related(db, kind, parent_id):
    return select(Record).where(Record.kind == kind, Record.parent_id == parent_id)


def lookup(db, kind, key):
    record = db.get(Record, key) if key else None
    if record is None or record.kind != kind:
        raise HTTPException(422, f"Choose a valid {kind.rstrip('s')} record.")
    return record


def save(db, actor, kind, payload: RecordInput, current=None, *, agency_ingress=False):
    if kind not in WRITE.get(actor.role, set()) and not agency_ingress:
        raise HTTPException(403, "Your role cannot change these records.")
    schema, statuses = SCHEMAS[kind]
    if payload.status not in statuses:
        raise HTTPException(422, "Choose a valid status.")
    read_only = {"days_open", "days_to_target", "closed_on", "jd_document", "ai_review",
                 "final_select_on", "duplicate_flag", "template_body"}
    editable = {key: value for key, value in payload.data.items() if not current or key not in read_only}
    try:
        data = schema.model_validate(editable).model_dump(mode="json")
    except ValidationError as error:
        raise HTTPException(422, [{"loc": ["body", "data", *issue["loc"]], "msg": issue["msg"]}
                                  for issue in error.errors()]) from error
    if current and current.version != payload.version:
        raise HTTPException(409, "This record has changed. Open it again before saving.")
    if current and (current.parent_id != payload.parent_id or current.agency_id != payload.agency_id):
        raise HTTPException(409, "The original record relationships must be retained.")
    parent_kind = PARENT.get(kind)
    if parent_kind:
        parent = lookup(db, parent_kind, payload.parent_id)
        if not agency_ingress:
            scoped_record(db, actor, parent_kind, parent.id)
        project_id = parent.id if parent_kind == "projects" else parent.project_id
    else:
        if payload.parent_id:
            raise HTTPException(422, "This record does not accept a parent.")
        parent = None
        project_id = None
    if payload.agency_id and kind != "candidates":
        raise HTTPException(422, "Agency assignment is only available on candidate submissions.")
    status = payload.status
    old_status = current.status if current else None
    key = current.unique_key if current else None
    if kind == "requisitions":
        if data["target"] < data["opened"]:
            raise HTTPException(422, "Target close date must be on or after the open date.")
        if data["backup_for"]:
            backup = scoped_record(db, actor, "requisitions", data["backup_for"])
            if backup.project_id != project_id or backup.id == (current.id if current else None):
                raise HTTPException(422, "Choose a different requisition in the same project.")
        has_jd = bool(data["jd"] or (current and current.data.get("jd_document")))
        if status == "Open" and has_jd:
            status = "Active"
        if status == "Active" and not has_jd:
            raise HTTPException(409, "Attach a job description before opening sourcing.")
        if current and current.data.get("jd_document"):
            data["jd_document"] = current.data["jd_document"]
        if status in {"Closed", "Cancelled"} and status != old_status and current:
            candidate_ids = select(Record.id).where(Record.kind == "candidates", Record.parent_id == current.id)
            pending = db.scalar(select(Record.id).where(Record.kind == "offers",
                              Record.parent_id.in_(candidate_ids), Record.status.in_(ACTIVE_OFFERS)).limit(1))
            if pending and (actor.role not in {"Admin", "Team Lead"} or not payload.reason):
                raise HTTPException(409, "Resolve active offers or enter a closure override reason.")
        if status in {"Closed", "Cancelled"}:
            data["closed_on"] = ((current.data.get("closed_on") if current else None)
                                 or date.today().isoformat())
    elif kind == "candidates":
        if not current and parent.status not in SOURCEABLE:
            raise HTTPException(409, "Candidates require an active requisition with a job description.")
        if actor.role == "Recruiter" and parent.data.get("recruiter") not in {"", actor.email}:
            raise HTTPException(403, "This requisition is assigned to another recruiter.")
        if status != old_status and status not in (CANDIDATE_STEPS[old_status] if current else {"Sourced"}):
            raise HTTPException(409, "This candidate stage change is not available.")
        if (data["source"] == "Agency") != bool(payload.agency_id):
            raise HTTPException(422, "Select an agency for an agency submission.")
        if payload.agency_id:
            agency = lookup(db, "agencies", payload.agency_id)
            if not current and agency.status != "Active":
                raise HTTPException(409, "This agency is inactive.")
        key = f"{parent.id}:{data['email']}"
        if current:
            data.update({field: current.data[field] for field in ("final_select_on", "ai_review", "duplicate_flag")
                         if field in current.data})
        if not current:
            duplicate = db.scalar(select(Record.id).where(Record.kind == "candidates",
                or_(Record.data["email"].as_string() == data["email"],
                    Record.data["phone"].as_string() == data["phone"] if data["phone"] else False)).limit(1))
            data["duplicate_flag"] = bool(duplicate)
            data["submitted_on"] = data["submitted_on"] or date.today().isoformat()
        if status == "Final Select" and status != old_status:
            data["final_select_on"] = date.today().isoformat()
    elif kind == "interviews":
        if parent.status not in {"Sourced", "Screening", "Interview Rounds"} and not current:
            raise HTTPException(409, "Interviews can be added before final selection.")
        if current and current.data["round"] != data["round"]:
            raise HTTPException(409, "The original interview round number must be retained.")
        key = f"{parent.id}:{data['round']}"
    elif kind == "offers":
        requisition = lookup(db, "requisitions", parent.parent_id)
        if not current and requisition.status != "Active":
            raise HTTPException(409, "Offers require an active requisition.")
        if data["joining_date"] < data["offer_date"]:
            raise HTTPException(422, "Joining date must be on or after the offer date.")
        if not current and (parent.status != "Final Select" or status not in {"Released", "Awaiting Response"}):
            raise HTTPException(409, "Release an offer after final selection.")
        if current and status != old_status and status not in OFFER_STEPS[old_status]:
            raise HTTPException(409, "This offer status change is not available.")
        if current and old_status in {"Joined", "Declined", "Lapsed"}:
            raise HTTPException(409, "Closed offers are retained as issued.")
        if data["template_id"]:
            template = scoped_record(db, actor, "templates", data["template_id"])
            project = lookup(db, "projects", project_id)
            if template.parent_id != project.parent_id or template.status != "Active":
                raise HTTPException(422, "Choose an active template for the project's client.")
            data["template_body"] = current.data.get("template_body", "") if current and (
                current.data["template_id"] == template.id) else template.data["body"]
        key = parent.id if status in ACTIVE_OFFERS else None
    elif kind == "resources" and data["end"] and data["end"] < data["start"]:
        raise HTTPException(422, "Allocation end must be on or after its start.")
    elif kind == "agencies" and data["msa_start"] and data["msa_end"] and data["msa_end"] < data["msa_start"]:
        raise HTTPException(422, "Contract end must be on or after its start.")
    if key:
        existing = db.scalar(select(Record.id).where(Record.kind == kind, Record.unique_key == key))
        if existing and (not current or existing != current.id):
            raise HTTPException(409, "This candidate submission, interview round, or active offer already exists.")
    if current:
        current.title = parent.title if kind == "offers" else payload.title
        current.unique_key = key
        change(db, current, actor, status, data, payload.reason, "update")
        record = current
    else:
        record = Record(kind=kind, title=parent.title if kind == "offers" else payload.title,
                        status=status, parent_id=payload.parent_id, project_id=project_id,
                        agency_id=payload.agency_id, data=data, unique_key=key,
                        created_by=actor.email, updated_by=actor.email)
        db.add(record)
        db.flush()
        db.add(Audit(record_id=record.id, actor=actor.email, action="create", current=status))
    if kind == "interviews":
        if parent.status in {"Sourced", "Screening"} and status in {"Scheduled", "Cleared"}:
            change(db, parent, actor, "Interview Rounds")
        if status == "Cleared":
            earlier_rounds = db.scalars(related(db, "interviews", parent.id).where(Record.status == "Scheduled"))
            for earlier in earlier_rounds:
                if earlier.id != record.id and earlier.data["round"] < data["round"]:
                    change(db, earlier, actor, "Cleared", reason=f"Advanced to round {data['round']}")
    if kind == "offers" and status != old_status:
        advance_offer(db, actor, record, parent)
    return record


def advance_offer(db, actor, offer, candidate):
    if offer.status in {"Released", "Awaiting Response"} and candidate.status == "Final Select":
        change(db, candidate, actor, "Offered")
    if offer.status in {"Declined", "Lapsed"}:
        change(db, candidate, actor, "Final Select")
    if offer.status == "Joined":
        joined = date.fromisoformat(offer.data["joining_date"])
        if joined > date.today():
            raise HTTPException(409, "Joining cannot be confirmed before the joining date.")
        change(db, candidate, actor, "Joined")
        placement = Record(kind="placements", title=candidate.title, status="Placed",
                           parent_id=candidate.id, project_id=candidate.project_id, agency_id=candidate.agency_id,
                           unique_key=candidate.id, created_by=actor.email, updated_by=actor.email,
                           data={"joined": joined.isoformat(), "offer_id": offer.id,
                                 "eligible_on": (joined + timedelta(days=settings.ta_resourcing_days)).isoformat(),
                                 "revenue": offer.data["amount"]})
        db.add(placement)
        db.flush()
        db.add(Audit(record_id=placement.id, actor=actor.email, action="create", current="Placed"))
        change(db, candidate, actor, "Placed")
        if candidate.agency_id:
            db.add(Outbox(id=f"joined:{placement.id}", event="agency.joined",
                          payload={"agency_id": candidate.agency_id, "candidate": reference(candidate),
                                   "joined": joined.isoformat()}))

