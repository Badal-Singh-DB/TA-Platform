"""Dry-run or commit a normalized Excel workbook through the hiring rules."""

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select

from .ta_data import SCHEMAS, Account, RecordInput, Session
from .ta_workflow import lock, save

ORDER = ("clients", "projects", "agencies", "templates", "resources", "requisitions", "candidates", "interviews", "offers")
RELATIONS = {"parent_ref": "parent_id", "agency_ref": "agency_id", "backup_for": "backup_for", "template_id": "template_id"}


def normalized(value, field):
    if isinstance(value, datetime):
        return value.isoformat() if field == "scheduled_at" else value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if field in {"fee", "commission", "amount"}:
        return str(value).replace("₹", "").replace(",", "").strip()
    if field == "phone":
        value = str(value).strip()
        return ("+" if value.startswith("+") else "") + re.sub(r"\D", "", value)
    return value.strip() if isinstance(value, str) else value


def import_workbook(path: Path, actor_email: str, apply: bool):
    if path.suffix.lower() != ".xlsx" or path.stat().st_size > 12 * 1024 * 1024:
        raise ValueError("Use an XLSX workbook no larger than 12 MB.")
    with ZipFile(path) as archive:
        if sum(item.file_size for item in archive.infolist()) > 80 * 1024 * 1024:
            raise ValueError("Expanded workbook is too large.")
    workbook = load_workbook(path, read_only=True, data_only=True)
    keys = {}
    outcomes = {}
    issues = []
    try:
        with Session() as db:
            lock(db)
            actor = db.scalar(select(Account).where(Account.email == actor_email.lower(),
                                                   Account.role == "Admin", Account.active.is_(True)))
            if not actor:
                raise ValueError("Use an active administrator account.")
            for kind in ORDER:
                if kind not in workbook.sheetnames:
                    continue
                source = workbook[kind].iter_rows(values_only=True)
                headers = [str(value).strip() if value is not None else "" for value in next(source, ())]
                if not headers or not {"key", "title", "status"}.issubset(headers) or len(set(headers)) != len(headers):
                    issues.append({"sheet": kind, "row": 1, "issue": "Unique key, title, and status headers are required."})
                    continue
                outcomes[kind] = {"read": 0, "valid": 0}
                for line, values in enumerate(source, 2):
                    if not any(value is not None for value in values):
                        continue
                    if line > 5001:
                        issues.append({"sheet": kind, "row": line, "issue": "Use at most 5,000 rows per sheet."})
                        break
                    outcomes[kind]["read"] += 1
                    if len(issues) >= 100:
                        issues.append({"sheet": kind, "row": line, "issue": "Stopped after 100 errors."})
                        break
                    row = {field: normalized(value, field) for field, value in zip(headers, values)
                           if field and value is not None}
                    alias = str(row.pop("key", ""))
                    title = row.pop("title", "")
                    status = row.pop("status", "")
                    if isinstance(status, str):
                        status = next((s for s in SCHEMAS[kind][1] if s.casefold() == status.casefold()), status)
                    relation = {}
                    try:
                        if not alias or alias in keys:
                            raise ValueError("A non-empty, workbook-wide unique key is required.")
                        for source_key, target in RELATIONS.items():
                            value = row.pop(source_key, None)
                            if value:
                                relation[target] = keys.get(str(value), str(value))
                        data = {**row, **{key: relation[key] for key in ("backup_for", "template_id") if key in relation}}
                        with db.begin_nested():
                            record = save(db, actor, kind, RecordInput(title=str(title), status=status,
                                          parent_id=relation.get("parent_id"), agency_id=relation.get("agency_id"), data=data))
                        keys[alias] = record.id
                        outcomes[kind]["valid"] += 1
                    except HTTPException as error:
                        issues.append({"sheet": kind, "row": line, "issue": error.detail})
                    except ValueError as error:
                        issues.append({"sheet": kind, "row": line, "issue": str(error).splitlines()[0]})
            if not outcomes:
                issues.append({"issue": "No supported data sheets were found."})
            if apply and not issues:
                db.commit()
            else:
                db.rollback()
    finally:
        workbook.close()
    return {"applied": apply and not issues, "counts": outcomes, "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    result = import_workbook(args.workbook, args.actor, args.apply)
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result["issues"] else 0)


if __name__ == "__main__":
    main()

