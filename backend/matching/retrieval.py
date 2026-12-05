"""Keyword retrieval, FAISS search, evidence scoring and duplicate review."""

import json
import re
from collections import defaultdict
from functools import lru_cache
from hashlib import blake2b
from itertools import pairwise

import faiss
import numpy as np
from rank_bm25 import BM25Okapi

from backend.app.ta_data import settings

from .fixtures import DATA
from .schemas import Filters, Job, Method, Resume

TOKEN = re.compile(r"[a-z0-9+#]+")
ALIASES = {
    "structured query language": "sql", "workflow orchestration": "airflow", "apache spark": "spark",
    "k8s": "kubernetes", "infrastructure as code": "terraform", "amazon web services": "aws",
    "reactjs": "react", "ts": "typescript", "web accessibility": "accessibility",
    "torch": "pytorch", "semantic search": "information retrieval", "threat modelling": "threat modeling",
    "security operations": "siem", "identity access management": "iam", "postgres": "postgresql",
}
STOPWORDS = {"a", "and", "in", "the", "of", "with", "for", "seniority", "required", "preferred"}


def canonical(value: str) -> str:
    cleaned = " ".join(TOKEN.findall(value.casefold()))
    return ALIASES.get(cleaned, cleaned)


def tokens(text: str, normalize: bool = False) -> list[str]:
    text = text.casefold()
    if normalize:
        for phrase, replacement in ALIASES.items():
            text = re.sub(rf"\b{re.escape(phrase)}\b", replacement, text)
    return [word for word in TOKEN.findall(text) if word not in STOPWORDS]


def lexical_vector(texts: list[str]) -> np.ndarray:
    matrix = np.zeros((len(texts), 512), dtype=np.float32)
    for row, text in enumerate(texts):
        words = tokens(text, normalize=True)
        features = words + [f"{a} {b}" for a, b in pairwise(words)]
        for feature in features:
            key = int.from_bytes(blake2b(feature.encode(), digest_size=4).digest(), "little")
            matrix[row, key % 512] += 1 if key & 512 else -1
    return matrix


class Embeddings:
    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.model = None
        if engine == "sentence-transformers":
            from sentence_transformers import SentenceTransformer

            self.model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device="cpu",
                                             trust_remote_code=False)
        elif engine != "local":
            raise ValueError("MATCH_EMBEDDER must be local or sentence-transformers.")

    def encode(self, texts: list[str]) -> np.ndarray:
        vectors = self.model.encode(texts, show_progress_bar=False) if self.model else lexical_vector(texts)
        vectors = np.asarray(vectors, dtype=np.float32, order="C")
        faiss.normalize_L2(vectors)
        return vectors


def profile_text(resume: Resume) -> str:
    profile = resume.profile
    return f"{' '.join(profile.prior_roles)}. Skills: {', '.join(profile.skills)}"


def job_text(job: Job) -> str:
    profile = job.profile
    return f"{profile.title} {' '.join(profile.required_skills)} {' '.join(profile.preferred_skills)}"


def meets(resume: Resume, filters: Filters) -> bool:
    profile = resume.profile
    return (
        (not filters.location or canonical(filters.location) == canonical(profile.location or ""))
        and (filters.minimum_years is None or (profile.years is not None and profile.years >= filters.minimum_years))
        and (not filters.seniority or profile.seniority == filters.seniority)
        and {canonical(skill) for skill in filters.skills} <= {canonical(skill) for skill in profile.skills}
    )


def evidence(job: Job, resume: Resume) -> dict:
    requirements = job.profile
    supplied = {canonical(skill): skill for skill in resume.profile.skills}
    required = {canonical(skill): skill for skill in requirements.required_skills}
    preferred = {canonical(skill): skill for skill in requirements.preferred_skills}
    matched = [supplied[key] for key in required if key in supplied]
    missing = [value for key, value in required.items() if key not in supplied]
    preferred_hits = [supplied[key] for key in preferred if key in supplied]
    required_ratio = len(matched) / len(required) if required else 0.0
    preferred_ratio = len(preferred_hits) / len(preferred) if preferred else 0.0
    years = resume.profile.years
    needed_years = requirements.minimum_years
    experience = min(1, years / needed_years) if years is not None and needed_years else float(years is not None)
    score = round(75 * required_ratio + 15 * preferred_ratio + 10 * experience)
    if matched:
        reason = "The profile lists " + ", ".join(matched) + " among the required skills."
    elif preferred_hits:
        reason = "The profile lists preferred skills " + ", ".join(preferred_hits) + "."
    else:
        role = next(iter(resume.profile.prior_roles), None)
        reason = f"The profile lists the role {role}, with no required skills evidenced." if role else (
            "The profile has no documented required skills.")
    if years is not None and needed_years:
        reason += f" It records {years:g} years of experience against a {needed_years:g}-year minimum."
    coverage = min(0.999, required_ratio * 0.85 + 0.15 * float(years is not None))
    return {"score": score, "reason": reason, "missing_skills": missing,
            "evidence_coverage": coverage, "matched_skills": matched}


@lru_cache(maxsize=1)
def confidence_bins() -> dict[int, float]:
    entries = json.loads((DATA / "labels.json").read_text(encoding="utf-8"))
    resumes = {row.id: row for row in read_resumes()}
    jobs = {row.id: row for row in read_jobs()}
    counts = defaultdict(lambda: [0, 0])
    for row in entries:
        if int(row["candidate_id"][1:]) % 2 != 0:
            continue
        item = evidence(jobs[row["job_id"]], resumes[row["candidate_id"]])
        slot = int(item["evidence_coverage"] * 4)
        counts[slot][0] += int(row["grade"] >= 2)
        counts[slot][1] += 1
    return {key: (relevant + 1) / (total + 2) for key, (relevant, total) in counts.items()}


def public_resume(resume: Resume) -> dict:
    return {"id": resume.id, "name": resume.name, **resume.profile.model_dump()}


class Library:
    def __init__(self, resumes: list[Resume], jobs: list[Job], encoder: Embeddings) -> None:
        self.rows = resumes
        self.resumes = {resume.id: resume for resume in resumes}
        self.jobs = {job.id: job for job in jobs}
        self.encoder = encoder
        self.terms = BM25Okapi([tokens(profile_text(resume)) for resume in resumes])
        self.vectors = encoder.encode([profile_text(resume) for resume in resumes])
        self.index = faiss.IndexFlatIP(self.vectors.shape[1])
        self.index.add(self.vectors)
        job_vectors = encoder.encode([job_text(job) for job in jobs])
        self.job_vectors = dict(zip(self.jobs, job_vectors))
        self.job_index = faiss.IndexFlatIP(job_vectors.shape[1])
        self.job_index.add(job_vectors)
        self.job_rows = jobs

    def search_jobs(self, query: str, k: int) -> list[Job]:
        if not query.strip():
            return self.job_rows[:k]
        _, indices = self.job_index.search(self.encoder.encode([query]), min(k, len(self.job_rows)))
        return [self.job_rows[int(index)] for index in indices[0]]

    def retrieve(self, query: str, k: int, method: Method, filters: Filters, allowed: set[str] | None = None,
                 job_id: str | None = None) -> list[Resume]:
        eligible = {i for i, row in enumerate(self.rows)
                    if (allowed is None or row.id in allowed) and meets(row, filters)}
        if not eligible or not query.strip():
            return [self.rows[i] for i in sorted(eligible)[:k]]
        scores = self.terms.get_scores(tokens(query))
        keyword = sorted(eligible, key=lambda i: (-scores[i], i))
        vector = self.job_vectors[job_id][None, :] if job_id else self.encoder.encode([query])
        distances, indices = self.index.search(vector, len(self.rows))
        similarity = {int(i): float(score) for i, score in zip(indices[0], distances[0]) if i in eligible}
        dense = sorted(eligible, key=lambda i: (-similarity[i], i))
        if method == "bm25":
            order = keyword
        elif method == "dense":
            order = dense
        else:
            combined: dict[int, float] = defaultdict(float)
            for ordering, weight in ((keyword, 1.0), (dense, 1.0)):
                for rank, index in enumerate(ordering[:max(k, 60)], 1):
                    combined[index] += weight / (60 + rank)
            order = sorted(combined, key=lambda i: (-combined[i], i))
        return [self.rows[i] for i in order[:k]]

    def matches(self, job: Job, k: int, method: Method, filters: Filters,
                allowed: set[str] | None = None) -> list[dict]:
        rows = self.retrieve(job_text(job), max(k, 30) if method == "evidence" else k,
                             method, filters, allowed, job.id)
        items = [self.explain(job, row) for row in rows]
        if method == "evidence":
            items.sort(key=lambda item: -item["score"])
        return items[:k]

    def explain(self, job: Job, resume: Resume) -> dict:
        result = evidence(job, resume)
        slot = int(result.pop("evidence_coverage") * 4)
        result["confidence"] = round(confidence_bins().get(slot, 0.5), 3)
        return {"candidate": public_resume(resume), **result}

    def duplicates(self, threshold: float = 0.85) -> list[dict]:
        blocks = defaultdict(list)
        for i, row in enumerate(self.rows):
            blocks["name", canonical(row.name)].append(i)
            blocks["email", row.email.casefold()].append(i)
        possible = {tuple(sorted((left, right))) for group in blocks.values()
                    for idx, left in enumerate(group) for right in group[idx + 1:]}
        pairs = []
        for left, right in sorted(possible):
            similarity = float(self.vectors[left] @ self.vectors[right])
            if similarity >= threshold:
                pairs.append({"ids": [self.rows[left].id, self.rows[right].id],
                              "similarity": round(min(1.0, similarity), 4)})
        return pairs


def read_resumes() -> list[Resume]:
    return [Resume.model_validate(row) for row in json.loads((DATA / "resumes.json").read_text(encoding="utf-8"))]


def read_jobs() -> list[Job]:
    return [Job.model_validate(row) for row in json.loads((DATA / "jobs.json").read_text(encoding="utf-8"))]


@lru_cache(maxsize=1)
def library() -> Library:
    return Library(read_resumes(), read_jobs(), Embeddings(settings.match_embedder))

