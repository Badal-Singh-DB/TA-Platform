"""Scoped operational counts, trends and allocation reporting."""

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from .ta_data import Record
from .ta_workflow import reference, serialize


def report(db, actor, project_id=None, start=None, end=None, client_id=None, recruiter=None, agency_id=None):
    today = date.today()
    end = end or today
    start = start or end - timedelta(days=55)
    query = select(Record).where(Record.kind == "projects")
    if actor.role not in {"Admin", "Leadership", "Finance"}:
        query = query.where(Record.id.in_(actor.project_ids))
    if project_id:
        query = query.where(Record.id == project_id)
    if client_id:
        query = query.where(Record.parent_id == client_id)
    projects = list(db.scalars(query))
    records = list(db.scalars(select(Record).where(Record.project_id.in_([p.id for p in projects]))))
    requisitions = [r for r in records if r.kind == "requisitions" and (
        not recruiter or r.data.get("recruiter") == recruiter)]
    req_ids = {r.id for r in requisitions}
    candidates = [r for r in records if r.kind == "candidates" and r.parent_id in req_ids and (
        not agency_id or r.agency_id == agency_id)]
    candidate_ids = {r.id for r in candidates}
    offers = [r for r in records if r.kind == "offers" and r.parent_id in candidate_ids]
    placements = [r for r in records if r.kind == "placements" and r.parent_id in candidate_ids]
    resources = [r for r in records if r.kind == "resources"]
    left, right = start.isoformat(), end.isoformat()

    def in_range(row, key):
        return left <= (row.data.get(key) or row.created_at[:10]) <= right

    period_candidates = [r for r in candidates if in_range(r, "submitted_on")]
    period_placements = [r for r in placements if in_range(r, "joined")]
    period_offers = [r for r in offers if in_range(r, "offer_date")]
    decided = [r for r in period_offers if r.status in {"Joined", "Declined"}]
    joined = sum(row.status == "Joined" for row in decided)
    counts = Counter(r.status for r in period_candidates)
    dated = [(r.data.get("submitted_on") or r.created_at[:10], "submissions") for r in period_candidates]
    dated += [(r.data["joined"], "joins") for r in period_placements]
    step = max(1, ((end-start).days+8)//8)
    buckets = [{"label": (start+timedelta(days=i*step)).isoformat(), "submissions": 0, "joins": 0}
               for i in range(min(8, (end-start).days//step+1))]
    for day, metric in dated:
        buckets[min(len(buckets)-1, (date.fromisoformat(day)-start).days//step)][metric] += 1
    active = [r for r in requisitions if r.status in {"Open", "Active", "On Hold"} and r.data["opened"] <= right]
    req_lookup = {r.id: r for r in requisitions}
    candidate_lookup = {r.id: r for r in candidates}
    elapsed = [(date.fromisoformat(p.data["joined"]) - date.fromisoformat(
        req_lookup[candidate_lookup[p.parent_id].parent_id].data["opened"])).days for p in period_placements]
    resource_rows = []
    headcount = Counter()
    for project in projects:
        allocations = [r for r in resources if r.project_id == project.id and r.status == "Active"
                       and r.data["start"] <= right and (r.data["end"] is None or r.data["end"] >= left)]
        current = [r for r in allocations if r.data["end"] is None or r.data["end"] >= right]
        headcount.update(r.data["role"] for r in current)
        required = project.data["required_capacity"]
        resource_rows.append({"id": project.id, "name": project.title, "allocated": len(current),
                              "period_headcount": len(allocations), "required": required,
                              "gap": len(current)-required, "benchmark": project.data["productivity_benchmark"],
                              "open": sum(r.project_id == project.id for r in active),
                              "onboarded": sum(r.project_id == project.id for r in period_placements)})
        if actor.role in {"Admin", "Finance", "Leadership", "Team Lead"}:
            resource_rows[-1]["revenue"] = str(sum((Decimal(r.data["revenue"]) for r in period_placements
                                                    if r.project_id == project.id), Decimal(0)))
    donor = next((r for r in sorted(resource_rows, key=lambda row: -row["gap"]) if r["gap"] > 0), None)
    recipient = next((r for r in sorted(resource_rows, key=lambda row: row["gap"]) if r["gap"] < 0), None)
    move = {"from": donor["name"], "to": recipient["name"], "count": min(donor["gap"], -recipient["gap"])} if donor and recipient else None
    recent = sorted(active, key=lambda row: (row.data["target"], row.title))[:5]
    cohort_years = sorted({r.data["joined"][:4] for r in placements}, reverse=True)
    cohorts = [{"year": year, "onboarded": sum(r.data["joined"].startswith(year) for r in placements)}
               for year in cohort_years]
    agencies = []
    if actor.role in {"Admin", "Finance", "Leadership", "Team Lead"}:
        agency_keys = {r.agency_id for r in period_candidates + period_placements if r.agency_id}
        for key in sorted(agency_keys):
            agency = db.get(Record, key)
            submitted = sum(r.agency_id == key for r in period_candidates)
            onboarded = sum(r.agency_id == key for r in period_placements)
            cohort_ids = {r.id for r in period_candidates if r.agency_id == key}
            converted = sum(r.agency_id == key and r.parent_id in cohort_ids for r in period_placements)
            row = {"agency": agency.title, "submissions": submitted, "onboarded": onboarded,
                   "conversion": round(100*converted/submitted) if submitted else None}
            if actor.role in {"Finance", "Admin"}:
                row["fee_percent"] = agency.data.get("commission")
            agencies.append(row)
    return {
        "start": left, "end": right, "open": len(active), "in_pipeline": sum(
            r.status not in {"Rejected", "Placed", "Joined"} for r in period_candidates),
        "interviews": sum(r.kind == "interviews" and r.parent_id in candidate_ids
                          and in_range(r, "scheduled_at") and r.status != "Cancelled" for r in records),
        "onboarded": len(period_placements), "offers_issued": len(period_offers),
        "acceptance_rate": round(100*joined/len(decided)) if decided else None,
        "time_to_fill": round(sum(elapsed)/len(elapsed)) if elapsed else None,
        "pipeline": [{"stage": stage, "count": counts[stage]} for stage in
                     ("Sourced", "Screening", "Interview Rounds", "Final Select", "Offered", "Placed")],
        "series": buckets, "recent": [serialize(db, r, actor) for r in recent],
        "allocation": resource_rows, "headcount": dict(headcount), "movement": move,
        "years": cohorts, "agencies": agencies,
    }


def agency_dashboard(db, actor):
    rows = db.scalars(select(Record).where(Record.kind == "candidates", Record.agency_id == actor.agency_id)
                      .order_by(Record.created_at.desc()).limit(500))
    status = {"Sourced": "Received", "Screening": "Under review", "Interview Rounds": "Interviewing",
              "Final Select": "In progress", "Offered": "In progress", "On Hold": "On hold",
              "Joined": "Joined", "Placed": "Joined", "Rejected": "Closed"}
    return [{"reference": reference(r), "name": r.title, "status": status[r.status],
             "submitted": r.data.get("submitted_on", r.created_at[:10])} for r in rows]

