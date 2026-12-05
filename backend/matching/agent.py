"""Bounded tools and structured fallback for the fictional library."""
import json
import logging
import re
from time import monotonic, perf_counter
from typing import Literal

from pydantic import Field

from .fixtures import LOCATIONS
from .provider import ProviderUnavailable, request_json
from .retrieval import ALIASES, Library, canonical, public_resume
from .schemas import AgentInput, Data, Filters

log = logging.getLogger(__name__)
TOOLS = {
    "search_candidates": {"filters": "location, skills, minimum_years, seniority"},
    "semantic_search": {"query": "search phrase"},
    "get_profile": {"id": "candidate ID"},
    "compare": {"id_a": "candidate ID", "id_b": "candidate ID"},
    "shortlist": {"job_id": "job ID", "ids": "up to 10 candidate IDs"},
}


class Decision(Data):
    name: Literal["search_candidates", "semantic_search", "get_profile", "compare", "shortlist", "finish"]
    arguments: dict = Field(default_factory=dict, max_length=5)


def merge(previous: Filters, new: Filters) -> Filters:
    return previous.model_copy(update=new.model_dump(exclude_unset=True))


def infer(query: str, known: set[str], filters: Filters) -> Filters:
    text = query.casefold()
    update = {}
    for city in LOCATIONS:
        if re.search(rf"\b{city.casefold()}\b", text):
            update["location"] = city
            break
    years = re.search(r"\b(\d{1,2})\s*\+?\s*years?\b", text)
    if years and int(years[1]) <= 60:
        update["minimum_years"] = int(years[1])
    skills = {canonical(name) for name in known | set(ALIASES)
              if re.search(rf"(?<![\w+#]){re.escape(name.casefold())}(?![\w+#])", text)}
    if skills:
        update["skills"] = sorted(set(filters.skills) | skills)[:12]
    seniority = re.search(r"\b(junior|mid|senior|lead)\b", text)
    if seniority:
        update["seniority"] = seniority[1].capitalize()
    return filters.model_copy(update=update)


def checked(value, table: dict) -> str:
    if not isinstance(value, str) or value not in table:
        raise ValueError("Unknown ID.")
    return value


def execute(catalog: Library, choice: Decision, filters: Filters, job_id: str | None) -> tuple[list[dict], Filters]:
    args = choice.arguments
    if choice.name == "search_candidates":
        filters = merge(filters, Filters.model_validate(args.get("filters", {})))
        if job_id:
            return catalog.matches(catalog.jobs[job_id], 12, "evidence", filters), filters
        rows = catalog.retrieve("", 12, "hybrid", filters)
        return [public_resume(row) for row in rows], filters
    if choice.name == "semantic_search":
        query = args.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 800:
            raise ValueError("Invalid query.")
        return [public_resume(row) for row in catalog.retrieve(query, 12, "hybrid", filters)], filters
    if choice.name == "get_profile":
        ids = [checked(args.get("id"), catalog.resumes)]
    elif choice.name == "compare":
        ids = [checked(args.get(key), catalog.resumes) for key in ("id_a", "id_b")]
    else:
        raw = args.get("ids")
        if not isinstance(raw, list) or not 1 <= len(raw) <= 10:
            raise ValueError("Choose up to 10 candidate IDs.")
        job_id = checked(args.get("job_id") or job_id, catalog.jobs)
        ids = [checked(value, catalog.resumes) for value in raw]
    rows = [catalog.explain(catalog.jobs[job_id], catalog.resumes[i]) if job_id
            else public_resume(catalog.resumes[i]) for i in dict.fromkeys(ids)]
    return rows, filters


def fallback(catalog: Library, request: AgentInput, filters: Filters, job_id: str | None):
    known = {skill for row in catalog.rows for skill in row.profile.skills}
    filters = infer(request.message, known, filters)
    ids = [identifier for identifier in re.findall(r"\bC\d{3}\b", request.message.upper())
           if identifier in catalog.resumes]
    text = request.message.casefold()
    choice = Decision(name="search_candidates")
    if "compare" in text and len(ids) == 2:
        choice = Decision(name="compare", arguments={"id_a": ids[0], "id_b": ids[1]})
    elif "shortlist" in text and job_id and ids:
        choice = Decision(name="shortlist", arguments={"ids": ids[:10], "job_id": job_id})
    elif len(ids) == 1 and ("profile" in text or text.strip() == ids[0].casefold()):
        choice = Decision(name="get_profile", arguments={"id": ids[0]})
    return execute(catalog, choice, filters, job_id)


def run_agent(catalog: Library, request: AgentInput, remembered: Filters, job_id: str | None,
              decide=request_json) -> dict:
    initial = merge(remembered, request.filters)
    filters = initial
    rows, calls = [], []
    deadline = monotonic() + 30
    if request.use_llm:
        for _ in range(6):
            if monotonic() >= deadline:
                break
            try:
                decision = decide("agent-v1", {"message": request.message, "job": job_id,
                    "filters": filters.model_dump(), "available_tools": TOOLS, "history": calls,
                    "latest_ids": [(row.get("candidate") or row)["id"] for row in rows[:8]]}, Decision)
                if decision.name == "finish" or (
                        decision.name == "shortlist" and "shortlist" not in request.message.casefold()):
                    break
                started = perf_counter()
                rows, filters = execute(catalog, decision, filters, job_id)
                arguments = dict(decision.arguments)
                if "query" in arguments:
                    arguments["query"] = {"characters": len(arguments["query"])}
                entry = {"tool": decision.name, "arguments": arguments, "results": len(rows),
                         "latency_ms": round((perf_counter() - started) * 1000, 2)}
                calls.append(entry)
                log.info(json.dumps({"event": "matching.tool", **entry}))
            except (ProviderUnavailable, ValueError):
                rows = []
                break
    mode = "agent"
    if not rows:
        rows, filters = fallback(catalog, request, initial, job_id)
        log.info(json.dumps({"event": "matching.structured_fallback", "job_id": job_id,
                             "filters": filters.model_dump(), "results": len(rows)}))
        mode = "structured"
    return {"rows": rows, "filters": filters.model_dump(), "mode": mode, "calls": calls, "job_id": job_id}
