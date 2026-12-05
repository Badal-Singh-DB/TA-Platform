"""Reproducible retrieval, duplicate, parsing and tool task metrics."""
import argparse
import json
import math
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from time import perf_counter, sleep

from sqlalchemy import select

from backend.app.ta_data import Base, Session, engine
from backend.matching.agent import run_agent
from backend.matching.api import Override, model_rerank
from backend.matching.fixtures import DATA
from backend.matching.provider import PROMPTS, ProviderUnavailable, parse
from backend.matching.retrieval import canonical, library
from backend.matching.schemas import AgentInput, Filters


def read(name: str):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def ranking_metrics(ordered: list[str], grades: dict[str, int]) -> dict:
    relevance = [grades.get(key, 0) for key in ordered]
    actual = sum((2**grade - 1) / math.log2(i + 2) for i, grade in enumerate(relevance[:10]))
    ideal = sum((2**grade - 1) / math.log2(i + 2)
                for i, grade in enumerate(sorted(grades.values(), reverse=True)[:10]))
    relevant = sum(grade >= 2 for grade in grades.values())
    return {"precision_at_5": sum(grade >= 2 for grade in relevance[:5]) / 5,
            "recall_at_20": sum(grade >= 2 for grade in relevance[:20]) / max(1, relevant),
            "ndcg_at_10": actual / ideal if ideal else 0.0}


def retrieval_report(labels: list[dict], live: bool = False) -> dict:
    catalog = library()
    grouped = defaultdict(dict)
    for row in labels:
        grouped[row["job_id"]][row["candidate_id"]] = row["grade"]
    output = {}
    for method in ("bm25", "dense", "hybrid", "evidence", *(("nvidia",) if live else ())):
        scores, times = [], []
        for job, grades in grouped.items():
            started = perf_counter()
            items = catalog.matches(catalog.jobs[job], 20, "hybrid" if method == "nvidia" else method,
                                    Filters(), allowed=set(grades))
            if method == "nvidia":
                items = model_rerank(catalog.jobs[job], items)
            times.append(1000 * (perf_counter() - started))
            scores.append(ranking_metrics([row["candidate"]["id"] for row in items], grades))
        output[method] = {key: round(mean(row[key] for row in scores), 4) for key in scores[0]}
        output[method]["p95_ms"] = round(sorted(times)[math.ceil(0.95 * len(times)) - 1], 2)
    return output


def duplicate_report() -> dict:
    truth = {tuple(sorted(pair)) for pair in read("duplicates")}
    predicted = {tuple(sorted(row["ids"])) for row in library().duplicates()}
    matches = len(truth & predicted)
    return {"labelled": len(truth), "flagged": len(predicted), "true_positives": matches,
            "precision": matches / max(1, len(predicted)), "recall": matches / len(truth)}


def calibration_report(labels: list[dict]) -> dict:
    catalog = library()
    holdout = [row for row in labels if int(row["candidate_id"][1:]) % 2]
    high = []
    errors = []
    for row in holdout:
        result = catalog.explain(catalog.jobs[row["job_id"]], catalog.resumes[row["candidate_id"]])
        relevant = int(row["grade"] >= 2)
        errors.append((result["confidence"] - relevant) ** 2)
        if result["confidence"] >= 0.8:
            high.append(relevant)
    return {"held_out": len(holdout), "high_confidence": len(high),
            "relevant_at_high_confidence": round(mean(high), 4) if high else None,
            "brier": round(mean(errors), 4)}


def agent_report(live: bool, limit: int | None) -> dict:
    catalog = library()
    tasks = read("agent_tasks")
    if limit:
        tasks = tasks[:limit]
    passed = provider_runs = 0
    for task in tasks:
        filters = Filters.model_validate(task.get("previous", {}))
        result = run_agent(catalog, AgentInput(message=task["message"], use_llm=live), filters, task.get("job"))
        rows = [row.get("candidate") or row for row in result["rows"]]
        actual_ids = {row["id"] for row in rows}
        matches = all(result["filters"].get(key) == value for key, value in task.get("expected", {}).items())
        passed += int(bool(rows) and matches and set(task.get("ids", [])) <= actual_ids)
        provider_runs += int(result["mode"] == "agent")
    return {"tasks": len(tasks), "passed": passed, "success_rate": round(passed / len(tasks), 4),
            "provider_assisted": provider_runs}


def parsing_report(limit: int | None, pace: float) -> dict:
    records = library().rows[:min(30, limit or 30)]

    def one(row):
        try:
            result = parse("resume", row.text)
        except ProviderUnavailable:
            return None
        expected, found = row.profile.model_dump(), result.model_dump()
        for key in ("skills", "prior_roles"):
            expected[key] = {canonical(value) for value in expected[key]}
            found[key] = {canonical(value) for value in found[key]}
        return {key: expected[key] == found[key] for key in expected}

    if pace:
        rows = []
        for record in records:
            started = perf_counter()
            rows.append(one(record))
            sleep(max(0, pace - (perf_counter() - started)))
    else:
        with ThreadPoolExecutor(max_workers=3) as workers:
            rows = list(workers.map(one, records))
    successful = [row for row in rows if row is not None]
    keys = records[0].profile.model_dump()
    rates = {key: round(sum(bool(row and row[key]) for row in rows) / len(rows), 4) for key in keys}
    return {"requested": len(rows), "valid": len(successful), "fields": rates,
            "accuracy": round(mean(rates.values()), 4)}


def with_feedback(labels: list[dict]) -> tuple[list[dict], int]:
    Base.metadata.create_all(engine)
    with Session() as db:
        feedback = {(row.job_id, row.candidate_id): row for row in db.scalars(select(Override).order_by(Override.id))}
    grades = {(row["job_id"], row["candidate_id"]): row["grade"] for row in labels}
    for key, row in feedback.items():
        grades[key] = min(3, row.new_score // 25)
    return [{"job_id": job, "candidate_id": candidate, "grade": grade}
            for (job, candidate), grade in grades.items()], len(feedback)


def collect(args) -> dict:
    catalog = library()
    labels = read("labels")
    result = {"encoder": catalog.encoder.engine, "suite": args.suite, "labelled_pairs": len(labels)}
    if args.suite in {"all", "retrieval"}:
        result["retrieval"] = retrieval_report(labels, args.live_rerank)
        result["calibration"] = calibration_report(labels)
        if args.feedback:
            merged, count = with_feedback(labels)
            result["feedback"] = {"reviewed_pairs": count, "ranking": retrieval_report(merged)}
    if args.suite in {"all", "duplicates"}:
        result["duplicates"] = duplicate_report()
    if args.suite in {"all", "agent"}:
        result["agent"] = agent_report(args.live_agent, args.limit)
    if args.suite in {"all", "parsing"}:
        result["parsing"] = parsing_report(args.limit, args.pace) if args.live else {"status": "skipped without --live"}
    return result


def commit_sha() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                timeout=3, check=False)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["all", "retrieval", "agent", "parsing", "duplicates"], default="all")
    parser.add_argument("--live", action="store_true", help="Use NVIDIA for parsing.")
    parser.add_argument("--live-agent", action="store_true", help="Use NVIDIA for agent tool selection.")
    parser.add_argument("--live-rerank", action="store_true", help="Evaluate the NVIDIA reranker.")
    parser.add_argument("--feedback", action="store_true", help="Report relevance with reviewer labels separately.")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--pace", type=float, default=2.2, help="Minimum seconds between live parsing requests.")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if not math.isfinite(args.pace) or not 0 <= args.pace <= 60:
        parser.error("--pace must be between 0 and 60 seconds")
    results = collect(args)
    now = datetime.now(UTC)
    results.update(commit=commit_sha(), prompts=sorted(item.stem for item in PROMPTS.glob("*.txt")),
                   timestamp=now.isoformat())
    directory = Path(__file__).with_name("results")
    directory.mkdir(exist_ok=True)
    previous = None
    for path in sorted(directory.glob("*.json"), reverse=True):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("suite") == args.suite and record.get("encoder") == results["encoder"]:
            previous = record
            break
    (directory / (now.strftime("%Y%m%dT%H%M%S_%fZ") + ".json")).write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))
    if previous and "retrieval" in previous and "retrieval" in results:
        print("Method      Previous NDCG@10  Current NDCG@10")
        for name, item in results["retrieval"].items():
            old = previous["retrieval"].get(name, {}).get("ndcg_at_10", "—")
            print(f"{name:12} {old!s:>16}  {item['ndcg_at_10']:>15.4f}")


if __name__ == "__main__":
    main()
