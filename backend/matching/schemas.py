"""Typed inputs for the synthetic candidate library and matching tools."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
Seniority = Literal["Junior", "Mid", "Senior", "Lead"]
Score = Annotated[int, Field(ge=0, le=100)]
SearchMethod = Literal["hybrid", "bm25", "dense"]
Method = Literal["hybrid", "bm25", "dense", "evidence"]


class Data(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Profile(Data):
    skills: list[Short] = Field(max_length=60)
    prior_roles: list[Short] = Field(max_length=20)
    years: float | None = Field(ge=0, le=60)
    education: Short | None
    location: Short | None
    seniority: Seniority | None


class JobProfile(Data):
    title: Short
    required_skills: list[Short] = Field(max_length=40)
    preferred_skills: list[Short] = Field(max_length=40)
    minimum_years: float | None = Field(ge=0, le=60)
    education: Short | None
    location: Short | None
    seniority: Seniority | None


class Resume(Data):
    id: Short
    name: Short
    email: Short
    text: Text
    profile: Profile


class Job(Data):
    id: Short
    text: Text
    profile: JobProfile


class ParseInput(Data):
    kind: Literal["resume", "job"]
    text: Text


class Filters(Data):
    location: Short | None = None
    skills: list[Short] = Field(default_factory=list, max_length=12)
    minimum_years: float | None = Field(default=None, ge=0, le=60)
    seniority: Seniority | None = None


class AgentInput(Data):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
    job_id: Short | None = None
    conversation_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")] | None = None
    filters: Filters = Field(default_factory=Filters)
    use_llm: bool = True


class OverrideInput(Data):
    candidate_id: Short
    job_id: Short
    score: Score
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=500)]


class RerankItem(Data):
    id: Short
    score: Score


class RerankOutput(Data):
    items: list[RerankItem] = Field(max_length=30)

