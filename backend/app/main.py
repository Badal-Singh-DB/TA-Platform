from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .db import Base, SessionLocal, engine, get_db
from .models import ContentItem
from .schemas import ContentCreate, ContentRead, ContentUpdate, DraftRequest, DraftResponse
from .services import generate_draft

app = FastAPI(title="LumaPress API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
Db = Annotated[Session, Depends(get_db)]


@app.on_event("startup")
def create_tables() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        if db.scalar(select(ContentItem.id).limit(1)) is None:
            db.add_all(
                [
                    ContentItem(
                        title="The art of the everyday",
                        slug="the-art-of-the-everyday",
                        excerpt="A considered edit of small luxuries designed to stay with you.",
                        body="The pieces we return to are rarely the loudest in the room. They are the ones with a point of view.",
                        channel="Journal",
                        status="Published",
                        author="Maya Chen",
                        published_at=datetime.now(timezone.utc),
                    ),
                    ContentItem(
                        title="Holiday gifting, with intention",
                        slug="holiday-gifting-with-intention",
                        excerpt="Thoughtful pieces for the people who make the season feel like home.",
                        body="Start with the ritual, then find the object that makes it feel personal.",
                        channel="Email",
                        status="In review",
                        author="Noah Williams",
                    ),
                    ContentItem(
                        title="Studio notes: a softer palette",
                        slug="studio-notes-a-softer-palette",
                        excerpt="Behind the scenes of our new warm neutrals collection.",
                        body="A palette inspired by sun-warmed stone, paper, and the last light of day.",
                        channel="Web",
                        status="Draft",
                        author="Maya Chen",
                    ),
                ]
            )
            db.commit()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "lumapress"}


@app.get("/api/content", response_model=list[ContentRead])
def list_content(db: Db, search: str = Query(default="", max_length=100), content_status: str = ""):
    query = select(ContentItem).order_by(ContentItem.updated_at.desc())
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.where(or_(ContentItem.title.ilike(term), ContentItem.excerpt.ilike(term)))
    if content_status:
        query = query.where(ContentItem.status == content_status)
    return db.scalars(query).all()


@app.post("/api/content", response_model=ContentRead, status_code=status.HTTP_201_CREATED)
def create_content(payload: ContentCreate, db: Db):
    item = ContentItem(**payload.model_dump())
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A content item with this slug already exists.") from exc
    return item


@app.patch("/api/content/{content_id}", response_model=ContentRead)
def update_content(content_id: int, payload: ContentUpdate, db: Db):
    item = db.get(ContentItem, content_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Content item not found.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, key, value)
    if item.status == "Published" and item.published_at is None:
        item.published_at = datetime.now(timezone.utc)
    try:
        db.commit()
        db.refresh(item)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A content item with this slug already exists.") from exc
    return item


@app.post("/api/ai/draft", response_model=DraftResponse)
def draft_content(payload: DraftRequest):
    try:
        return generate_draft(payload.brief, payload.channel)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
