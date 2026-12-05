"""Replay authored synthetic reviews into an isolated database and compare metrics."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

REVIEWS = (
    ("J05", "C021", 95, "Verified cloud security, identity, threat modelling and incident response experience."),
    ("J02", "C022", 98, "Confirmed platform operations and the required cloud infrastructure skills."),
    ("J04", "C023", 92, "Confirmed retrieval research and practical Python and PyTorch experience."),
    ("J03", "C024", 98, "Confirmed all four required frontend skills in prior work."),
    ("J01", "C025", 24, "Reporting experience with SQL lacks the required pipeline skills."),
    ("J02", "C026", 15, "QA automation does not evidence platform responsibilities."),
    ("J01", "C028", 54, "Python and SQL are evidenced, with pipeline orchestration and Spark gaps."),
)


def main() -> None:
    with TemporaryDirectory() as scratch:
        os.environ["TA_DATABASE_URL"] = "sqlite:///" + (Path(scratch) / "replay.db").as_posix()
        os.environ["TA_DEMO"] = "true"
        os.environ["TA_SECURE_COOKIES"] = "false"

        from fastapi.testclient import TestClient

        from backend.app.ta import app
        from backend.app.ta_data import engine
        from backend.matching.evals.run import main as evaluate

        try:
            with TestClient(app, headers={"X-TA-Client": "workspace"}) as client:
                client.post("/api/ta/login", json={
                    "email": "maya@demo.example", "password": "TA-Platform-demo-2026!",
                }).raise_for_status()
                for job_id, candidate_id, score, reason in REVIEWS:
                    client.post("/api/ta/matching/overrides", json={
                        "job_id": job_id, "candidate_id": candidate_id, "score": score, "reason": reason,
                    }).raise_for_status()
            sys.argv[1:] = ["--suite", "retrieval", "--feedback"]
            evaluate()
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
