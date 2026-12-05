from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ContentBase(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    slug: str = Field(min_length=1, max_length=220)
    excerpt: str = ""
    body: str = ""
    channel: str = "Web"
    status: str = "Draft"


class ContentCreate(ContentBase):
    pass


class ContentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=180)
    slug: str | None = Field(default=None, min_length=1, max_length=220)
    excerpt: str | None = None
    body: str | None = None
    channel: str | None = None
    status: str | None = None


class ContentRead(ContentBase):
    id: int
    author: str
    updated_at: datetime
    published_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class DraftRequest(BaseModel):
    brief: str = Field(min_length=8, max_length=4000)
    channel: str = "Web"


class DraftResponse(BaseModel):
    title: str
    excerpt: str
    body: str
