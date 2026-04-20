# RecruitMind AI

RecruitMind AI is an end-to-end resume intelligence platform built as a production-style showcase for agentic hiring workflows. It ingests PDF resumes, extracts structured candidate profiles, indexes evidence into a vector store, evaluates candidates against jobs with an agent-style reasoning loop, keeps humans in the approval path, and exposes the whole system through a React operations dashboard plus a natural-language hiring assistant.

This repository now contains both:

- deterministic local verification for fast regression testing
- live OpenAI verification for the real provider path

## What It Does

- Uploads PDF resumes and parses them into structured candidate profiles
- Chunks and embeds resume evidence for retrieval-backed analysis
- Stores jobs, resumes, evaluations, reviews, audit logs, and chat history
- Runs an analysis agent that scores fit, summarizes strengths and gaps, flags anomalies, and ranks candidates
- Lets human reviewers approve, reject, or request more analysis
- Streams agent activity and chat answers into the frontend
- Exposes analytics for match score distribution, anomaly counts, and skill frequency
- **Recruiter Copilot:** A deeply integrated context-aware chat assistant that dynamically pulls structured profile history, candidate gaps, required skills, and RAG-retrieved evidence.

## Verified State

The current codebase has been validated with:

- `pytest backend/tests`
- `npm run lint`
- `npm run build`
- `python scripts/run_eval_test.py`
- `python scripts/run_live_openai_eval.py`
- `python scripts/benchmark_agent.py --count 10`
- a headless browser pass over `Dashboard`, `Upload`, `Jobs`, `Review`, and `Analytics` against a running backend and frontend

The live OpenAI verification pass now explicitly confirms:

- the app is actually using `OpenAILLMProvider`
- the app is actually using `OpenAIEmbeddingProvider`
- live scoring, chat, job enhancement, compare, review, and analytics all work together end to end
- **Context injection:** The chat model accurately receives structured arrays of education and work history.

## Stack

- Backend: FastAPI, SQLAlchemy, Pydantic, OpenAI SDK, PyMuPDF
- Frontend: React, Vite, React Router, TanStack Query, Zustand, Recharts
- Storage: SQLite by default, local file storage, pluggable vector store
- AI: OpenAI Responses API for LLM tasks and OpenAI embeddings for retrieval
- Local fallback: deterministic mock LLM and hash-based embeddings for offline tests

## Repository Layout

```text
backend/
  app/
    ai.py              # OpenAI + mock provider implementations
    agents.py          # Resume analysis agent
    copilot.py         # Agentic chat, playbook routing, context generation, and RAG retrieval
    config.py          # Settings and environment loading
    db.py              # SQLAlchemy session and engine
    models.py          # ORM schema
    pipeline.py        # PDF extraction, sectioning, chunking, heuristics
    schemas.py         # Pydantic API schemas
    services.py        # Provider container, SSE, ingestion/index orchestration
    vector_store.py    # Memory and Chroma-compatible vector storage
  tests/
    test_analysis_guardrails.py
    test_end_to_end.py
    test_scoring_resilience.py
  main.py              # FastAPI routes and app wiring

frontend/
  src/
    api/client.js      # API wrappers and SSE/chat stream helpers
    components/        # Layout, cards, chat panel, feed, kanban, visuals
    pages/             # Dashboard, Upload, Jobs, Review, Analytics
    store/uiStore.js   # Shared UI state
    App.jsx            # Route definitions
  index.css            # Global CSS custom properties and UI styling
  README.md            # Frontend-specific architecture documentation

scripts/
  seed_demo_data.py        # Idempotent demo seeding into a running backend
  run_eval_test.py         # Hard deterministic regression harness
  run_live_openai_eval.py  # Live OpenAI end-to-end harness
  benchmark_agent.py       # Throughput benchmark

docker-compose.yml         # Local two-service dev stack
README.md                  # This document
```

## System Architecture

### 1. Resume ingestion

1. A PDF is uploaded through `/api/resumes/upload`.
2. The backend stores the file and creates a `Resume` record.
3. A FastAPI background task calls `ServiceContainer.process_resume()`.
4. The pipeline extracts raw text, detects sections, generates a thumbnail, builds chunks, and extracts a structured profile (education, history, skills).
5. Resume chunks are embedded and inserted into the vector store.

### 2. Job indexing

1. A job is created through `/api/jobs/`.
2. The job description plus each required skill are embedded.
3. The resulting vectors are stored under the job owner id.

### 3. Agentic evaluation

`ResumeAnalysisAgent` performs a structured evaluation loop that combines:

- candidate profile inspection
- vector-backed evidence retrieval
- skill matching
- anomaly detection
- pool comparison
- LLM synthesis into a final hiring recommendation

The final evaluation is normalized before persistence so live LLM output shape differences do not break the API. The code now handles:

- score values expressed as either `0..1` or `0..100`
- confidence values expressed as numbers or labels like `high`
- evidence returned as a dictionary, list, or string
- query filter skill casing differences in live chat parsing

### 4. Human-in-the-loop review

Reviewers can:

- request follow-up analysis on edge cases
- formally approve or reject candidates with an audit trail
- manually compare the top 3 candidates against the pool
- read explicit gap/risk explanations before trusting a score
- view the original PDF document safely in a new tab

### 5. Copilot Intelligence

The `RecruiterCopilot` sits alongside the standard UI, capable of:
- Understanding the user's active role context and active candidate context.
- Running fuzzy keyword matching against names to correctly latch onto a candidate if the user asks about them.
- Parsing queries into structured JSON to filter database records.
- Running similarity search (`top_k=8`) across the vector store to dig up deep evidence inside resumes.
- Injecting the raw parsed work history and education timeline so the LLM doesn't have to guess dates and employers.
- Supporting multiple operating modes (`ask`, `plan`, `run`, `monitor`) to tune the interaction style.
- Executing specialized playbook logic (e.g. role intake, outreach, interview planning).

Reviewers can also use the copilot to:
- approve a candidate
- reject a candidate
- flag a candidate
- request more analysis with an additional prompt
- delete conversation threads when they are no longer needed

Review decisions synchronize back to the evaluation state and generate audit log entries.

### 6. Natural-language hiring assistant

`ChatAgent` supports:

- candidate search by skills, years, and score thresholds
- candidate comparisons
- weakness summaries
- bulk approval commands

Responses stream back via server-sent events. The frontend ensures smooth, jank-free rendering by using requestAnimationFrame batching and deferring markdown parsing until streaming is complete.

## Backend Modules

### `backend/main.py`

Defines the FastAPI app, CORS, route handlers, analytics endpoints, chat streaming, health status, and background analysis entrypoints.

The `/health` endpoint now returns the active provider stack so you can verify whether the app is actually running in OpenAI mode or mock mode.

### `backend/app/ai.py`

Contains:

- `OpenAILLMProvider`
- `OpenAIEmbeddingProvider`
- `MockLLMProvider`
- `HashEmbeddingProvider`

OpenAI mode is driven by:

- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `OPENAI_CHAT_MODEL`
- `OPENAI_EMBEDDING_MODEL`
- `LLM_MODE`
- `EMBEDDING_MODE`

### `backend/app/agents.py`

Contains:

- `ResumeAnalysisAgent`
- `ChatAgent`

This is where ranking, anomaly detection, review-state preservation, compare behavior, chat approvals, and output normalization live.

### `backend/app/services.py`

Creates the service container that owns:

- the configured embedder
- the configured LLM
- the vector store (including a highly optimized vectorized memory store for fast local similarity search)
- the SSE manager
- the concurrency semaphore for analysis

### `backend/app/pipeline.py`

Handles:

- PDF text extraction
- section detection
- chunk construction
- thumbnail generation
- heuristic profile extraction fallback
- skill normalization

### `backend/app/models.py`

Defines:

- `Resume`
- `ResumeChunk`
- `Job`
- `Evaluation`
- `Review`
- `AuditLog`
- `Conversation`
- `ConversationTurn`

The timestamp defaults have been updated to timezone-aware UTC helpers to avoid `datetime.utcnow()` deprecation warnings.

## Frontend Pages

### Dashboard

- system overview metrics
- active job selector
- live agent activity feed
- latest candidate cards
- integrated chat panel

### Upload

- drag-and-drop PDF upload
- parse progress
- parsed candidate library

### Jobs

- create new job descriptions
- run AI enhancement on job text
- analyze the candidate pool

### Review

- kanban-style review state columns
- detailed reviewer workspace
- reasoning trace
- compare top candidates
- request additional analysis

### Analytics

- overall operational metrics
- score distribution
- skill frequency heat

## Environment Configuration

Create a repo-root `.env` from `.env.example`.

Important variables:

```env
OPENAI_API_KEY=
OPENAI_MODEL=gpt-4.1-mini
OPENAI_CHAT_MODEL=gpt-4.1-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small

LLM_MODE=openai
EMBEDDING_MODE=openai
VECTOR_STORE=memory

DATABASE_URL=sqlite:///./backend/data/recruitmind.db
UPLOAD_DIR=backend/data/uploads
THUMBNAIL_DIR=backend/data/thumbnails
VECTOR_DATA_DIR=backend/data/vector

FRONTEND_ORIGIN=http://localhost:5173
MAX_CONCURRENT_ANALYSIS=5
ALLOW_DEMO_SEEDING=true
```

Notes:

- do not commit `.env`
- if `OPENAI_API_KEY` is missing or the modes are set to `mock`, the app falls back to deterministic local providers
- the live harness overrides database and file storage paths so it does not pollute your main local data

## Running Locally

### Option A: manual development

Backend:

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Frontend:

```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

Open:

- frontend: `http://localhost:5173`
- backend health: `http://localhost:8000/health`

### Option B: Docker Compose

```bash
docker compose up --build
```

This starts:

- backend on `http://localhost:8000`
- frontend on `http://localhost:5173`

## Health And Provider Verification

Use the health endpoint to verify the runtime provider stack:

```bash
curl http://localhost:8000/health
```

Expected live-mode fields:

- `llm_provider: OpenAILLMProvider`
- `embedding_provider: OpenAIEmbeddingProvider`
- `llm_mode: openai`
- `embedding_mode: openai`
- `openai_configured: true`

The frontend top bar also reflects the active provider pair instead of a hardcoded label.

## Demo Data

Seed the running backend with sample candidates and jobs:

```bash
python scripts/seed_demo_data.py --base-url http://localhost:8000
```

The seed script is now idempotent by filename and job title, so repeated runs do not keep duplicating demo entities.

## Verification Commands

### Unit and integration tests

```bash
pytest backend/tests
```

Covers:

- guardrails for analyzing only fully parsed resumes
- end-to-end mock workflow across upload, analysis, review, compare, chat, and analytics
- scoring stability and re-analysis behavior

### Hard deterministic evaluation harness

```bash
python scripts/run_eval_test.py
```

This is a stronger mock-backed scenario runner that validates:

- ranking correctness across multiple jobs
- anomaly flagging
- compare API correctness
- duplicate upload handling
- bulk approval idempotency
- analytics consistency

### Live OpenAI end-to-end harness

```bash
python scripts/run_live_openai_eval.py
```

This is the real provider test. It:

- forces `openai` modes
- isolates runtime storage into `scripts/_live_openai_eval`
- fails if the app silently falls back off OpenAI providers
- uploads a challenging resume pool
- runs job enhancement, analysis, compare, review, chat, and analytics checks

This is the best single command for proving the system really works with your `OPENAI_API_KEY`.

### Throughput benchmark

```bash
python scripts/benchmark_agent.py --count 10
```

Measures upload and analysis throughput using synthetic resumes.

### Frontend validation

```bash
cd frontend
npm run lint
npm run build
```

## Browser Validation Workflow

The browser sweep used during verification covered:

- `/`
- `/upload`
- `/jobs`
- `/review`
- `/analytics`

It confirmed:

- the frontend can load against the running backend
- live data appears in the dashboard
- chat quick actions stream visible results into the UI
- jobs, review boards, analytics, and upload states all render correctly

If you want to re-run that manually, start both servers and navigate through the routes above, or use `agent-browser` for a headless scripted pass.

## Important API Groups

### Resumes

- `GET /api/resumes/`
- `POST /api/resumes/upload`
- `GET /api/resumes/{resume_id}`
- `GET /api/resumes/{resume_id}/pdf`
- `GET /api/resumes/{resume_id}/chunks`
- `DELETE /api/resumes/{resume_id}`

### Jobs

- `GET /api/jobs/`
- `POST /api/jobs/`
- `GET /api/jobs/{job_id}`
- `PUT /api/jobs/{job_id}`
- `DELETE /api/jobs/{job_id}`
- `POST /api/jobs/{job_id}/enhance`

### Analysis

- `POST /api/analyze/resume/{resume_id}`
- `POST /api/analyze/job/{job_id}`
- `POST /api/analyze/compare`
- `GET /api/analyze/status/{job_id}`

### Reviews and audit

- `GET /api/reviews/`
- `POST /api/reviews/`
- `PUT /api/reviews/{review_id}`
- `GET /api/reviews/audit-log`

### Analytics and chat

- `GET /api/analytics/overview`
- `GET /api/analytics/skills`
- `GET /api/analytics/scores/{job_id}`
- `POST /api/chat/`
- `GET /api/chat/suggestions`

## Troubleshooting

### Analysis returns `409`

That means one or more resumes have not finished parsing. Wait until `parse_status` becomes `done`.

### The app appears to be in mock mode

Check:

- `.env` contains `OPENAI_API_KEY`
- `LLM_MODE=openai`
- `EMBEDDING_MODE=openai`
- `GET /health` reports `OpenAILLMProvider` and `OpenAIEmbeddingProvider`

### Live provider behavior differs from mock behavior

That is expected to some degree, but the backend now normalizes common live-output inconsistencies so API contracts remain stable.

### The UI has duplicate seeded data

Use the updated `scripts/seed_demo_data.py`. It skips sample resumes and jobs that already exist by filename/title.

## Current Status

RecruitMind AI is now in a state where you can:

- run it locally with a real OpenAI key
- verify it with deterministic tests
- verify it again with a live OpenAI end-to-end harness
- inspect the real provider stack through `/health`
- use the frontend against a live backend and see the verified workflow working end to end
