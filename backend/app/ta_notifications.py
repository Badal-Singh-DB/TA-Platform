"""Deliver queued notifications via a configured Power Automate HTTP flow."""

from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select

from .ta_auth import external_url
from .ta_data import Account, Outbox, Session, settings, stamp
from .ta_reports import report
from .ta_workflow import lock


def enqueue_weekly(db, today):
    if today.weekday() != 0:
        return
    key = f"weekly:{today.isoformat()}"
    if db.get(Outbox, key):
        return
    admin = db.scalar(select(Account).where(Account.role == "Admin", Account.active.is_(True)).limit(1))
    if not admin:
        return
    metrics = report(db, admin, start=today - timedelta(days=7), end=today - timedelta(days=1))
    db.add(Outbox(id=key, event="performance.weekly",
                  payload={field: metrics[field] for field in ("start", "end", "open", "in_pipeline",
                                                              "onboarded", "offers_issued", "acceptance_rate",
                                                              "time_to_fill")}))


def deliver():
    url = external_url(settings.ta_power_automate_url.get_secret_value())
    if not url:
        raise RuntimeError("Configure the Power Automate flow URL.")
    india = timezone(timedelta(hours=5, minutes=30))
    with Session.begin() as db:
        lock(db)
        enqueue_weekly(db, datetime.now(india).date())
    with Session() as db:
        pending_ids = list(db.scalars(select(Outbox.id).where(Outbox.delivered_at.is_(None))
                                      .order_by(Outbox.created_at).limit(100)))
    sent, failed = 0, 0
    with httpx.Client(timeout=12) as client:
        for item_id in pending_ids:
            with Session.begin() as db:
                row = db.scalar(select(Outbox).where(Outbox.id == item_id,
                                Outbox.delivered_at.is_(None)).with_for_update(skip_locked=True))
                if not row:
                    continue
                try:
                    result = client.post(url, json={"id": row.id, "event": row.event, "payload": row.payload},
                                         headers={"Idempotency-Key": row.id})
                    result.raise_for_status()
                except httpx.HTTPError:
                    failed += 1
                    continue
                row.delivered_at = stamp()
                sent += 1
    print(f"Delivered {sent}; pending retry {failed}")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(deliver())

