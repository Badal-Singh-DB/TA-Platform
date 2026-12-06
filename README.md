# TA Platform

Recruiting workspace built with React, Vite, FastAPI and SQLAlchemy. The workspace uses synthetic records in demo mode and supports PostgreSQL for deployment. The previous LumaPress API remains available under its original Python entry point for compatibility.

## Run locally

From this folder in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn backend.app.ta:app --host 127.0.0.1 --port 0
```

Open the loopback URL printed by Uvicorn. With demo mode enabled, the application opens the synthetic workspace. To test a different role, sign out and use `recruiter@demo.example` or `agency@demo.example` with password `TA-Platform-demo-2026!`. Sign in as `maya@demo.example` for administrator access.

For frontend editing, start the API with `--port 8000` and run `npm.cmd --prefix frontend run dev` from the project root. Vite proxies API requests to FastAPI. Keep runtime settings in the ignored `.env` or injected environment variables. See [the environment template](.env.example).

## Hiring workflow

1. Create a client, project and requisition. Add a job description to make an open requisition sourceable.
2. Open the requisition's related records and add a candidate. Enter screening notes and attach a resume in the Documents tab.
3. Schedule interview rounds from the candidate record and record each outcome. Move the candidate to Final Select after team confirmation.
4. Add an offer from the selected candidate. Record the response and confirm joining to create a placement. A declined or lapsed offer stays in history and can be reissued as a new offer.
5. Review delivery, capacity and agency reports. Search the record lists and export reporting tables as CSV.

## Talent matching portfolio

Open **Talent matching** in the workspace sidebar. This workbench uses its own fictional candidate and job library. Existing recruiting records are outside its search index, evaluation set, and agent tools.

```mermaid
flowchart LR
  UI[React matching workbench] --> API[FastAPI matching routes]
  API --> Search[BM25 and FAISS]
  Search --> Rank[Reciprocal rank fusion and evidence scoring]
  API --> Model[NVIDIA structured parsing, reranking and tools]
  API --> Storage[(Conversation memory and score reviews)]
  Fixtures[Synthetic library and relevance labels] --> Search
  Fixtures --> Eval[Evaluation runner]
  Rank --> Eval
```

The **local** encoder uses normalized skill aliases and hashed text features and works offline. For semantic transformer embeddings, install `backend/requirements-embeddings.txt` in the same virtual environment and set `MATCH_EMBEDDER=sentence-transformers`. The first run downloads `all-MiniLM-L6-v2`. Give NVIDIA requests only fictional text. The provider key stays server-side in `NVIDIA_API_KEY`.

### 60-second demo

1. Open **Job matches** and compare **Keyword** with **Evidence ranking** for Data Engineer.
2. Review a result's reason, missing requirements, and confidence. Save a sample score correction with a reason.
3. Open **Search assistant**, ask for Python candidates, and follow with “only those in Pune”.
4. Open **Duplicate review** to see the flagged pairs. With NVIDIA configured, load the sample job in **Document parsing** and extract its fields.

```powershell
.\.venv\Scripts\python.exe -m backend.matching.evals.run --suite all
.\.venv\Scripts\python.exe -m backend.matching.evals.run --suite parsing --live
.\.venv\Scripts\python.exe -m backend.matching.evals.run --suite retrieval --feedback
```

The optional `--live-agent` and `--live-rerank` flags call NVIDIA. Runs write JSON with the encoder, enabled suites, prompt versions, and Git revision when available. See [Measured results](METRICS.md), [Portfolio bullets](RESUME_BULLETS.md), and [the labelling rules](backend/matching/data/LABELING.md).

## Verification

```powershell
$env:TA_DATABASE_URL = 'sqlite:///./ta-platform-verification.db'
$env:DATABASE_URL = 'sqlite:///./lumapress-verification.db'
.\.venv\Scripts\python.exe -c "import os, pytest; os.environ['NVIDIA_API_KEY']=''; raise SystemExit(pytest.main(['-q','--tb=short']))"
npm.cmd --prefix frontend run build
```

The tests exercise local APIs without contacting Microsoft or NVIDIA. To enable the provider, inject a rotated `NVIDIA_API_KEY` server-side. The application uses NVIDIA's OpenAI-compatible endpoint and `nvidia/nemotron-3.5-lightning-30b-a3b`. Screening accepts text, DOCX, and PDFs with a text layer, retains recruiter control of the score and summary, and uses equal-weight skill overlap until approved weights are configured. Paste the text of image-only scans into the relevant record.

## Deployment and proposal coverage

For the React demo on Streamlit Community Cloud, use `streamlit_app.py` as the entry point. See the [Streamlit deployment instructions](docs/deployment.md#streamlit-community-cloud).

See [deployment and acceptance notes](docs/deployment.md) for the supported application workflows and the Microsoft tenant, migration, and production acceptance dependencies.

