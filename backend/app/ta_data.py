"""Persistence and validated inputs for the talent acquisition workspace."""

from datetime import date, datetime, timezone
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import ForeignKey, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from sqlalchemy.types import JSON, LargeBinary, String, Text


class Settings(BaseSettings):
    match_embedder: str = "local"
    ta_database_url: str = "sqlite:///./ta-platform.db"
    ta_demo: bool = True
    ta_secure_cookies: bool = False
    ta_admin_email: str = ""
    ta_admin_entra_subject: str = ""
    ta_admin_password: SecretStr = SecretStr("")
    ta_zip_token: SecretStr = SecretStr("")
    ta_forms_token: SecretStr = SecretStr("")
    ta_agency_forms_url: str = ""
    ta_power_bi_url: str = ""
    ta_power_automate_url: SecretStr = SecretStr("")
    ta_entra_tenant: str = ""
    ta_entra_client: str = ""
    ta_entra_secret: SecretStr = SecretStr("")
    ta_entra_redirect: str = ""
    ta_sharepoint_client: str = ""
    ta_sharepoint_secret: SecretStr = SecretStr("")
    ta_sharepoint_drive: str = ""
    ta_sharepoint_folder: str = ""
    ta_resourcing_days: int = Field(default=90, ge=1, le=3650)
    nvidia_api_key: SecretStr = SecretStr("")
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
sqlite = settings.ta_database_url.startswith("sqlite")
engine = create_engine(settings.ta_database_url, pool_pre_ping=True,
                       connect_args={"check_same_thread": False, "timeout": 15} if sqlite else {})


if sqlite:
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")


Session = sessionmaker(bind=engine, expire_on_commit=False)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def identifier():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class Record(Base):
    __tablename__ = "ta_records"
    __table_args__ = (UniqueConstraint("kind", "unique_key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=identifier)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(180))
    status: Mapped[str] = mapped_column(String(32), index=True)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("ta_records.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("ta_records.id"), index=True)
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("ta_records.id"), index=True)
    unique_key: Mapped[str | None] = mapped_column(String(320))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String(35), default=stamp)
    updated_at: Mapped[str] = mapped_column(String(35), default=stamp)
    created_by: Mapped[str] = mapped_column(String(180))
    updated_by: Mapped[str] = mapped_column(String(180))
    version: Mapped[int] = mapped_column(default=1)


class Account(Base):
    __tablename__ = "ta_accounts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=identifier)
    email: Mapped[str] = mapped_column(String(180), unique=True)
    name: Mapped[str] = mapped_column(String(180))
    role: Mapped[str] = mapped_column(String(32))
    password: Mapped[str] = mapped_column(String(200), default="")
    project_ids: Mapped[list] = mapped_column(JSON, default=list)
    agency_id: Mapped[str | None] = mapped_column(ForeignKey("ta_records.id"))
    active: Mapped[bool] = mapped_column(default=True)
    entra_subject: Mapped[str | None] = mapped_column(String(100), unique=True)


class LoginSession(Base):
    __tablename__ = "ta_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("ta_accounts.id"), index=True)
    expires: Mapped[int] = mapped_column(index=True)


class LoginThrottle(Base):
    __tablename__ = "ta_login_throttle"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int] = mapped_column(default=0)
    expires: Mapped[int] = mapped_column()


class Audit(Base):
    __tablename__ = "ta_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("ta_records.id"), index=True)
    actor: Mapped[str] = mapped_column(String(180))
    occurred_at: Mapped[str] = mapped_column(String(35), default=stamp)
    action: Mapped[str] = mapped_column(String(32))
    previous: Mapped[str | None] = mapped_column(String(32))
    current: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text, default="")


class Document(Base):
    __tablename__ = "ta_documents"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=identifier)
    record_id: Mapped[str] = mapped_column(ForeignKey("ta_records.id"), index=True)
    filename: Mapped[str] = mapped_column(String(180))
    payload: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[str] = mapped_column(String(35), default=stamp)


class SharePointDocument(Base):
    __tablename__ = "ta_sharepoint_documents"
    document_id: Mapped[str] = mapped_column(ForeignKey("ta_documents.id"), primary_key=True)
    drive_id: Mapped[str] = mapped_column(String(256))
    item_id: Mapped[str] = mapped_column(String(256))
    checksum: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[str] = mapped_column(String(35), default=stamp)


class WriteLock(Base):
    __tablename__ = "ta_write_lock"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(default=0)


class Outbox(Base):
    __tablename__ = "ta_outbox"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    event: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(35), default=stamp)
    delivered_at: Mapped[str | None] = mapped_column(String(35))


Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]
Long = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20000)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=180, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Money = Annotated[str, StringConstraints(pattern=r"^\d{1,12}(?:\.\d{1,2})?$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Client(Input):
    location: Short = ""
    contact: Short = ""


class Project(Input):
    location: Short = ""
    manager: Short = ""
    fee: Money = "0"
    payment_process: Long = ""
    contact: Short = ""
    required_capacity: int = Field(default=0, ge=0, le=5000)
    productivity_benchmark: float = Field(default=0, ge=0, le=1000)
    template: Short = ""


class Requisition(Input):
    hiring_manager: Short = ""
    business_unit: Short = ""
    team: Short = ""
    reference: Short = ""
    requisition_type: Literal["New", "Backfill"] = "New"
    opened: date
    target: date
    jd: Long = ""
    backup_for: Short = ""
    recruiter: Short = ""


class Candidate(Input):
    email: Email
    phone: Short = ""
    source: Literal["Direct", "Agency"] = "Direct"
    resume: Long = ""
    score: int | None = Field(default=None, ge=0, le=100)
    summary: Long = ""
    referral: bool = False
    submitted_on: date | None = None


class Interview(Input):
    round: int = Field(ge=1, le=100)
    scheduled_at: datetime
    outcome: Long = ""


class Offer(Input):
    offer_date: date
    joining_date: date
    amount: Money = "0"
    template_id: Short = ""


class Placement(Input):
    joined: date
    revenue: Money = "0"
    eligible_on: date
    offer_id: Short


class Agency(Input):
    email: Email
    msa_start: date | None = None
    msa_end: date | None = None
    commission: Money = "0"
    payment_terms: Long = ""


class Resource(Input):
    role: Literal["Recruiter", "Coordinator", "Team Lead", "Analyst"]
    start: date
    end: date | None = None


class Template(Input):
    body: Long = ""


Role = Literal["Admin", "Recruiter", "Coordinator", "Team Lead", "Leadership", "Finance", "Agency"]


class AccountInput(Input):
    email: Email
    name: Short = Field(min_length=1)
    role: Role
    password: SecretStr = Field(default=SecretStr(""), min_length=12, max_length=256)
    project_ids: list[Short] = Field(default_factory=list, max_length=500)
    agency_id: str | None = None
    entra_subject: Short | None = None
    active: bool = True


class RecordInput(Input):
    title: Short = Field(min_length=1)
    status: Short = Field(min_length=1)
    parent_id: Short | None = None
    agency_id: Short | None = None
    data: dict = Field(default_factory=dict, max_length=30)
    reason: Long = ""
    version: int | None = Field(default=None, ge=1)


SCHEMAS = {
    "clients": (Client, ("Active", "Inactive")),
    "projects": (Project, ("Active", "Inactive")),
    "requisitions": (Requisition, ("Yet to Open", "Open", "Active", "On Hold", "Cancelled", "Closed")),
    "candidates": (Candidate, ("Sourced", "Screening", "Interview Rounds", "Final Select", "Offered", "Joined", "Rejected", "On Hold", "Placed")),
    "interviews": (Interview, ("Scheduled", "Cleared", "Rejected", "Cancelled")),
    "offers": (Offer, ("Released", "Awaiting Response", "Accepted", "Declined", "Lapsed", "Joined")),
    "placements": (Placement, ("Placed",)),
    "agencies": (Agency, ("Active", "Inactive")),
    "resources": (Resource, ("Active", "Inactive")),
    "templates": (Template, ("Active", "Inactive")),
}
PREFIX = dict(zip(SCHEMAS, ("CLI", "PRJ", "REQ", "CAN", "INT", "OFR", "PLC", "AGN", "RES", "TPL")))
PARENT = {"projects": "clients", "requisitions": "projects", "candidates": "requisitions",
          "interviews": "candidates", "offers": "candidates", "placements": "candidates",
          "resources": "projects", "templates": "clients"}
ACTIVE_OFFERS = {"Released", "Awaiting Response", "Accepted"}

