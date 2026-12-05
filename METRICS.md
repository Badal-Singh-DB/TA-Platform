# Measured results

All results use fictional documents and manually graded synthetic pairs. The ranking evaluation compares 20 judged candidates per role across five roles. Unjudged candidates are outside this pool. Recall@20 is consequently an upper-bound sanity check for the tested pool. The p95 values measure the local ranking function over five evaluated roles and vary by machine.

## Local retrieval benchmark

| Method | Precision@5 | Recall@20 | NDCG@10 | p95 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 0.68 | 1.00 | 0.9473 | 67.24 ms |
| FAISS with local text vectors | 0.64 | 1.00 | 0.9574 | 27.95 ms |
| Reciprocal rank fusion | 0.68 | 1.00 | 0.9579 | 12.26 ms |
| Hybrid with evidence reranking | 0.68 | 1.00 | 0.9935 | 13.33 ms |

The largest ranking gain came from rubric-based evidence scoring after retrieval. Relative to the prior row, NDCG@10 rose by 0.0101 with local vectors, 0.0005 with rank fusion, and 0.0356 with evidence reranking. These are within-corpus comparisons. The vector-only precision@5 was lower than keyword retrieval.

With the optional MiniLM Sentence Transformers encoder, vector-only NDCG@10 was **0.9272**, hybrid was **0.9631**, and evidence reranking reached **0.9942**. All used the same 100 labels. Reproduce with `MATCH_EMBEDDER=sentence-transformers` set and `python -m backend.matching.evals.run --suite all`.

## Other verification

| Measure | Observed result | Command |
| --- | --- | --- |
| Corpus and labels | 300 resumes, 40 jobs, 100 relevance labels | `python -m backend.matching.fixtures`, then `python -m backend.matching.evals.run --suite all` |
| Local ranking and latency | See table above | `python -m backend.matching.evals.run --suite all --feedback` |
| Live NVIDIA resume parsing | 30/30 valid responses and 100% exact field accuracy on the 30 authored resumes, using paced requests | `python -m backend.matching.evals.run --suite parsing --live` |
| Confidence on held-out labels | 8/8 pairs at confidence ≥0.8 were relevant among 50 held-out pairs. Brier score 0.0296 | `python -m backend.matching.evals.run --suite retrieval` |
| Duplicate review | 15/15 planted pairs flagged. Precision 1.00 and recall 1.00 | `python -m backend.matching.evals.run --suite duplicates` |
| Structured assistant fallback | 20/20 scripted tasks passed | `python -m backend.matching.evals.run --suite agent` |
| Live tool selection sample | 3/3 tasks completed. NVIDIA selected tools for 1 task and 2 recovered through the local fallback | `python -m backend.matching.evals.run --suite agent --live-agent --limit 3` |
| App tests | 25 passed | `python -m pytest -q` with the verification environment in [README.md](README.md) |

The first unpaced parsing run received four provider rate-limit responses and scored 86.67% overall. The paced run counted all requested documents and obtained valid responses for all 30. These fixtures use consistent layouts and explicitly stated facts. Neither parsing result estimates accuracy on applicant documents.

## Reviewer feedback replay

Running `python -m backend.matching.evals.replay_reviews` posts seven authored synthetic score reviews through the API into a temporary database. With these additional labels, evidence NDCG@10 was **0.9952**, up from **0.9935** on the original judged pool. The label pool changed, so this comparison measures sensitivity to additional reviewer labels. It does not establish a trained model improvement.

Raw results are stored in [backend/matching/evals/results](backend/matching/evals/results). The reports record prompt versions and use a null commit when the checkout has no Git revision.
