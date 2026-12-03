# ProspectAI

An AI sales-intelligence agent for B2B teams. It scores and qualifies leads, researches
prospects across the CRM, drafts outreach grounded in real account data, and proposes
next steps. Nothing the AI suggests changes data until a person approves it.

> **Status.** All features are built and tested. The AI features need an OpenAI-compatible
> provider (`LLM_API_KEY`), which isn't configured in this repository's published results
> yet. Until it is, AI actions are disabled in the UI and the AI evaluation is reported as
> *not run*. Nothing is simulated or estimated. See [Limitations](#limitations).

![Dashboard](docs/screenshots/dashboard.png)

## What it does

- **Leads, companies and pipeline**: a CRM workspace with search and filters, CSV import
  with a per-row validation report, bulk actions, stage history and follow-up tasks.
- **Hybrid lead scoring**: five deterministic criteria (industry, size, title, purchasing
  power, geography) plus two AI rubric criteria (business need, product fit). Each score
  comes with its breakdown, signals, missing information and a recommended action. If the
  AI step fails, the score falls back to rules-only and is labelled as a fallback.
- **AI sales agent**: a fixed LangGraph workflow that interprets an objective, searches
  and enriches candidates, scores and ranks them, then proposes actions and outreach. Each
  step and tool call is traced and shown live. Tools are allow-listed per step and
  validated, and write tools only create approval requests.
- **Grounded outreach**: every personalised fact cites its source and is checked against
  the record. Invented figures, leftover placeholders and name-only personalisation are
  flagged. There is no template fallback posing as a personalised email.
- **Approval center**: agent proposals (stage changes, follow-ups, assignments, outreach,
  bulk qualification) wait for a human decision. Each decision is executed under a row
  lock and recorded in the audit trail.
- **Evaluation**: a labelled 120-lead dataset with precision, recall, F1, calibration and
  error analysis for each scoring strategy, plus outreach and agent suites. Results are
  stored and shown in the app.

| | |
|---|---|
| ![Lead detail](docs/screenshots/lead-detail.png) | ![Approval center](docs/screenshots/approvals.png) |
| ![Pipeline](docs/screenshots/pipeline.png) | ![Evaluation](docs/screenshots/evaluation.png) |
| ![Leads](docs/screenshots/leads.png) | |

## Architecture

```mermaid
flowchart LR
  UI[React SPA<br/>nginx] -- /api --> API[FastAPI<br/>routers → services → repositories]
  API --> DB[(PostgreSQL 16<br/>+ pgvector)]
  API -- enqueue --> R[(Redis)]
  R --> W[Celery worker<br/>LangGraph agent]
  W --> API2[same service layer] --> DB
  API & W --> LLM[[OpenAI-compatible LLM]]
```

- **Backend**: Python 3.12, FastAPI, async SQLAlchemy 2, Alembic, Pydantic 2, LangGraph,
  Celery. JWT access tokens with rotating refresh cookies and reuse detection, role-based
  access (admin, manager, sales rep), and rate limits on login and AI spend. Untrusted text
  is fenced off from prompts and screened for injection.
- **Frontend**: React 19, TypeScript, Vite, TanStack Query, React Router, Tailwind and
  shadcn/ui. API types are generated from the backend's OpenAPI schema.
- **Infrastructure**: Docker Compose (Postgres with pgvector, Redis, migrations, API,
  worker, and nginx serving the app).

Design decisions and their reasoning are in
[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md#12-decisions).

## Quick start

Requires Docker with Compose v2.

```bash
cp .env.example .env
```

In `.env`, set `JWT_SECRET_KEY` (at least 32 random characters) and `SEED_DEMO_PASSWORD`.
Then start the stack and load the demo data:

```bash
docker compose up -d --build --wait
```

```bash
docker compose exec api python -m app.db.seed
```

Open **http://localhost:8080** and sign in with any demo user and your `SEED_DEMO_PASSWORD`:

| Email | Role |
|---|---|
| `admin@prospectai.example` | Admin: everything, plus user management |
| `manager@prospectai.example` | Manager: reassign, delete, decide any approval |
| `sam.ortiz@prospectai.example` | Sales rep: works their own leads |

The seed loads 60 synthetic companies, about 390 leads, follow-ups and stage history, and
gives every lead a rules-only score. AI scores are never seeded; they only come from real
model calls.

### Enabling AI

Set `LLM_API_KEY`, and optionally `LLM_BASE_URL` and `LLM_MODEL`, in `.env`. Any
OpenAI-compatible provider works, including OpenAI, Groq, OpenRouter and Ollama (see
`.env.example`). Then apply it:

```bash
docker compose up -d
```

AI scoring, outreach generation, the sales agent and semantic company search then become
available. Admins can build the company embedding index under Settings → AI provider.

## Development

The backend runs on the host against Compose's Postgres and Redis, reading `backend/.env`
(another copy of `.env.example`; its `DATABASE_URL` already points at Compose's Postgres):

```bash
docker compose up -d db redis
```

```bash
cd backend && uv sync && uv run alembic upgrade head && uv run uvicorn app.main:create_app --factory --reload
```

The frontend dev server proxies `/api` to `http://localhost:8000`:

```bash
cd frontend && npm install && npm run dev
```

More detail in [frontend/README.md](frontend/README.md).

## Tests

| Suite | Command | What it covers |
|---|---|---|
| Backend | `cd backend && uv run pytest` | Unit and integration tests against real Postgres and Redis: auth and RBAC, every API, CSV import, scoring rules, grounding, the approval state machine and concurrency, agent tools, limits and recovery, migrations, and evaluation metrics. Live-LLM tests skip without a key. |
| Frontend | `cd frontend && npm test` | Every page rendered on the real route tree with schema-typed fixtures, plus the API client's session handling. |
| End-to-end | `scripts/e2e.sh` | Builds and starts the full Compose stack on separate ports, seeds it and runs Playwright: sign-in and session, leads and stage changes, follow-ups, approvals (approve and reject), role restrictions, and every page loading without console errors. |

Lint and types: `uv run ruff check . && uv run mypy app` for the backend; `npm run typecheck`
and `npm run lint` for the frontend. [CI](.github/workflows/ci.yml) runs all of the above
on every push and pull request.

## Evaluation results

Lead qualification on the 120-lead labelled dataset (45 qualified). A lead counts as
predicted qualified when its band is *high*. 95% Wilson intervals are shown in brackets.

| Strategy | Precision | Recall | F1 | Accuracy | Brier | ECE |
|---|---|---|---|---|---|---|
| Rules baseline | 45.9% (36–56%) | 100.0% (92–100%) | 0.629 | 55.8% | 0.395 | 0.467 |
| AI only | not run (needs `LLM_API_KEY`) | | | | | |
| Hybrid | not run (needs `LLM_API_KEY`) | | | | | |

The rules baseline misses no qualified lead but over-qualifies: 53 of its 98 *high* calls
are wrong. Most of those leads fail on business need, which exists only in free text that
rules can't read, and the rest mostly on contact role. That gap is what the AI rubric
criteria exist to close.

Method, dataset construction, error analysis and how to add the AI results:
[docs/EVALUATION.md](docs/EVALUATION.md).

## Project layout

```
backend/    FastAPI app, agent, Celery tasks, migrations, seed, evaluation, tests
frontend/   React app, component tests (src/**/*.test.tsx) and Playwright suite (e2e/)
scripts/    e2e.sh: the full-stack end-to-end run used locally and in CI
docs/       implementation plan and decisions, evaluation report, screenshots
```

## Limitations

- **AI results are pending a provider key.** The AI-only and hybrid scoring evaluations,
  outreach quality and agent task completion have not been measured. The agent and
  outreach flows are covered by tests that use a scripted model, but they have not run
  against a real model end to end in this repository.
- **Synthetic data.** The demo CRM and the evaluation set are generated, and labelled by a
  written rule. Results describe behaviour on that rule, not on real buyers, and 120 items
  give wide confidence intervals.
- **No outbound email.** Approved drafts are marked approved; sending is out of scope.
- **Hardening still to do for a production deployment:** TLS termination, a Content
  Security Policy, and secret management beyond environment variables.
