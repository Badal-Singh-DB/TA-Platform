# Portfolio bullets

- Built an NVIDIA-powered resume and job-description parser with Pydantic validation and retry feedback. Extracted all scored fields correctly on 30/30 synthetic resumes in a paced live run.
- Built BM25 and FAISS retrieval with reciprocal rank fusion and evidence-based reranking over 300 synthetic resumes. Raised NDCG@10 from 0.9473 to 0.9935 across 100 judged resume–job pairs, returning score, rationale, missing skills, and confidence with each match.
- Built a stateful recruiting search assistant, auditable score reviews, and duplicate detection. The structured fallback passed 20/20 scripted tasks and duplicate review recovered all 15 planted pairs. Verified the workspace with 25 passing tests.

The supplied brief contains a placeholder for the full job description. These bullets describe the implemented and measured capabilities in [METRICS.md](METRICS.md).
