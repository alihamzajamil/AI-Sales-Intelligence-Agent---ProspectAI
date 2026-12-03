# ProspectAI — Implementation Plan

Status: **draft for review** · Last updated: 2026-12-02

This document is the working plan for building ProspectAI. It records what exists
today, the decisions taken before writing code, and the milestone order with the
test gate each milestone has to pass before the next one starts.

---

## 0. Starting point

| Item | Finding |
|---|---|
| Repository | Empty apart from `Rules.md` (coding standards). Not a git repository yet. |
| Python | 3.11, 3.12, 3.14 available. Backend will target **3.12** (best library support for LangGraph, asyncpg, Celery). |
| Node | v24 / npm 11. |
| Package tooling | `uv` available — used for the Python backend (fast, lockfile, reproducible CI). |
| Docker | Docker 29 + Compose v5 installed; daemon was **not running** at inspection time. |
| PostgreSQL | Homebrew psql 17 client present. The app will run Postgres 16 + pgvector in Docker rather than relying on the host install. |
| LLM | No API key in the environment. Ollama installed with no models pulled. Machine is an Intel (x86_64) Mac with 16 GB RAM, so local models run CPU-only and slowly. **Provider choice is an open decision (see §12).** |

`Rules.md` governs every milestone: simple over clever, explicit error handling,
typed code, business logic out of routes, comments that explain *why*, and tests run
before anything is called done.

---

## 1. Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[React + Vite SPA<br/>TanStack Query, shadcn/ui]
  end

  subgraph API[FastAPI service]
    R[Routers /api/v1] --> S[Services<br/>business rules]
    S --> REPO[Repositories<br/>SQLAlchemy 2.0]
    S --> AI[AI layer<br/>LLM provider · scoring · outreach]
    S --> APPR[Approval executor]
  end

  subgraph Worker[Celery worker]
    G[LangGraph agent] --> T[Tool registry<br/>validated, allow-listed]
    T --> S2[Same service layer]
    B[Bulk scoring / embeddings]
  end

  UI -- JWT --> R
  R -- enqueue --> Q[(Redis)]
  Q --> Worker
  REPO --> DB[(PostgreSQL 16<br/>+ pgvector)]
  S2 --> DB
  G -- checkpoints --> DB
  AI --> LLM[[OpenAI-compatible<br/>LLM endpoint]]
  G --> LLM
```

Key rules:

* **Routes are thin.** They validate input, resolve dependencies, call one service
  method, and map domain errors to HTTP errors.
* **One write path.** Every mutation — from a user, the agent, or an approved action —
  goes through the service layer. The agent never touches SQLAlchemy sessions or SQL.
* **The agent cannot write directly.** Write-type tools (`update_lead_status`,
  `create_follow_up`, `generate_outreach`, assignment, bulk qualification) only create
  `approval_requests` in `pending_approval`. Execution happens later, through the
  approval executor, after a human decision.
* **Untrusted text stays data.** Lead/company descriptions, CSV contents and notes are
  passed to the LLM inside clearly delimited data blocks, never concatenated into
  instructions (§8).

### Backend layout

```
backend/
  app/
    main.py              # app factory, middleware, router registration
    core/                # config, security (JWT, hashing), logging, request IDs, rate limits, errors
    db/                  # engine/session, base model, migrations (alembic/), seed/
    models/              # SQLAlchemy ORM models
    schemas/             # Pydantic request/response + AI structured-output schemas
    repositories/        # query logic only; no business rules
    services/            # leads, companies, scoring, outreach, approvals, pipeline, follow-ups, dashboard
    ai/                  # LLM provider abstraction, embeddings, prompt templates, injection guard
    agents/
      graphs/            # LangGraph graph definition
      nodes/             # one module per node
      tools/             # tool schemas + registry + execution policy
      state/             # typed agent state
    evaluation/          # metrics, runners, report generation (also runnable as `python -m evaluation.run`)
    tasks/               # Celery app + tasks
    api/v1/              # routers
  tests/
    unit/ integration/ agent/ security/
frontend/
  src/
    pages/               # one lazily loaded module per route
    features/            # page-specific pieces (score panel, approval controls, agent run parsing, ...)
    components/          # layout shell, shared status/empty/error components, shadcn/ui primitives (ui/)
    api/                 # TanStack Query hooks per resource
    lib/api/             # typed client, error envelope, generated OpenAPI types (schema.d.ts)
    auth/ theme/ hooks/  # session context, light/dark theme, URL-state and debounce hooks
    test/                # msw server, typed fixtures, render helper
  e2e/                   # Playwright (M12)
datasets/                # demo dataset + labeled evaluation datasets
docs/                    # this plan, architecture notes, evaluation report
```

---

## 2. Database schema

PostgreSQL 16 with the `vector` extension. UUID primary keys, `created_at`/`updated_at`
on mutable tables, Alembic migrations from the first milestone.

| Table | Purpose / notable columns | Indexes |
|---|---|---|
| `users` | email (unique), full_name, hashed_password (argon2), role `admin \| manager \| sales_rep`, is_active | email |
| `refresh_tokens` | user_id, token_hash, expires_at, revoked_at, replaced_by — enables rotation + reuse detection | user_id, token_hash |
| `companies` | name, domain (unique), website, industry, employee_count, employee_range, revenue_range, country, founded_year, description, products_services[], target_segments[], sales_notes, data_source `synthetic \| public_dataset \| import`, embedding `vector(N)`, search tsvector | industry, country, employee_count, GIN(tsv), HNSW(embedding) |
| `company_insights` | company_id, kind `challenge \| need \| summary`, content, **provenance** `dataset \| ai_generated`, model, evidence (source fields used) — keeps AI assumptions physically separate from dataset facts | company_id |
| `leads` | first/last name, job_title, seniority, department, email (unique), linkedin_url (nullable), company_id, stage, source, owner_id, notes, latest_score (denormalised for sorting) | stage, owner_id, company_id, created_at, latest_score, trigram(first_name), trigram(last_name), trigram(email) |
| `lead_stage_events` | lead_id, from_stage, to_stage, actor, at — powers conversion stats | lead_id, at |
| `scoring_profiles` | name, version, is_active, ICP definition (target industries, size range, titles/seniority, countries), criteria weights, qualification thresholds, product description | is_active |
| `lead_scores` | lead_id, profile_id, profile_snapshot (JSON), method `rules \| ai \| hybrid`, score, qualification, per-criterion breakdown, reasoning, positive/negative signals, missing_information, recommended_action, model, prompt_version, tokens, cost_usd, latency_ms | (lead_id, created_at) |
| `sales_playbooks` | name, persona guidance, value propositions, objection handling, product info, is_default | — |
| `outreach_drafts` | lead_id, email_type, tone, subject, body, personalization_facts (fact → source field), grounding report, status `draft \| pending_approval \| approved \| rejected`, version, parent_id, model, created_by / agent_run_id | lead_id, status |
| `follow_up_tasks` | lead_id, title, due_date, priority, status `open \| done \| cancelled`, notes, assignee_id, origin `manual \| agent` | (assignee_id, status, due_date), lead_id |
| `approval_requests` | action_type, payload (proposed changes, schema-validated per type), explanation, status `pending_approval \| approved \| rejected \| executed \| failed`, requested_by (user or agent_run), decided_by, decided_at, decision_note, executed_at, execution_result | (status, created_at), agent_run_id |
| `audit_logs` | actor_type `user \| agent \| system`, actor_id, action, entity_type, entity_id, before, after, request_id | (entity_type, entity_id), created_at |
| `agent_runs` | user_id, objective, status, parsed target profile, final summary, iteration/tool-call counts, tokens, cost_usd, error, started/finished | (user_id, created_at), status |
| `agent_trace_steps` | run_id, seq, node, kind `llm \| tool \| guard \| error`, tool_name, input, output, status, attempt, latency_ms, tokens | (run_id, seq) |
| `evaluation_datasets` | name, version, path, item_count, checksum | name+version unique |
| `evaluation_runs` | dataset_id, suite `scoring \| outreach \| agent`, config (models, strategy, profile), metrics, started/finished | suite, created_at |
| `evaluation_results` | run_id, item_key, strategy, expected, predicted, score, details | run_id |

Multi-row operations (approve-and-execute, bulk operations, stage change + stage event
+ audit log, CSV import) run inside one transaction. Approval execution takes a
`SELECT … FOR UPDATE` lock and transitions only from `approved`, so a rejected or
already-executed request can never run.

---

## 3. Hybrid lead scoring

Scoring is driven by the active **scoring profile** (user-editable, versioned; each
score stores a snapshot of the profile it used so history stays comparable).

| Criterion | Source | How it is computed |
|---|---|---|
| Industry fit | Rules | target industry = 1.0, adjacent industry (configured map) = 0.5, otherwise 0 |
| Company size | Rules | inside the target range = 1.0, linear decay outside it |
| Job title relevance | Rules | seniority level × department/keyword match against target personas |
| Purchasing power | Rules | revenue band × buyer seniority |
| Business need | AI | rubric level from description/notes: none / weak / moderate / strong |
| Product fit | AI | rubric level against the profile's product description |

* The LLM never invents the final number. It returns **discrete rubric levels** plus
  cited evidence through a Pydantic schema; levels map to fixed values.
* Final score = Σ(weight × criterion) / Σ(weights of criteria that could be evaluated),
  scaled to 0–100. Criteria with missing data are marked `unknown`, excluded from the
  denominator and listed under `missing_information`.
* Qualification thresholds (high / medium / low) are profile settings.
* If the LLM call fails or returns invalid output after retries, the score is still
  produced from the rule criteria and flagged `ai_unavailable` — never silently
  passed off as a full hybrid score.

---

## 4. AI Sales Intelligence Agent (LangGraph)

```mermaid
flowchart TD
  A[understand_objective<br/>LLM → TargetProfile] --> B[search_candidates<br/>search_leads · search_companies]
  B -->|too few results & budget left| R[refine_search<br/>LLM broadens criteria] --> B
  B --> C[enrich<br/>get_lead_details · retrieve_company_information]
  C --> D[score<br/>score_lead]
  D --> E[analyze_and_recommend<br/>signals, ranking, next actions]
  E --> F[propose_actions<br/>get_sales_playbook · create_follow_up · update_lead_status → approvals]
  F --> G[draft_outreach<br/>generate_outreach → pending drafts]
  G --> H[summarize<br/>final research report]
```

* **State** is a typed model: objective, target profile, candidates, enriched records,
  scores, recommendations, proposed approval IDs, draft IDs, errors, counters.
* **Tool registry**: each tool has a Pydantic input/output schema, a per-node
  allow-list, a timeout and a retry policy (exponential backoff for transient errors,
  no retry for validation errors). Calls outside the allow-list are refused and traced.
* **Limits**: max graph iterations, max tool calls per run, max LLM calls per run,
  overall wall-clock timeout — all configurable.
* **Recovery**: a failed tool call is retried; if it still fails, the error is recorded
  in state and the node continues with partial data (e.g. one lead can't be enriched →
  it is dropped, the others continue). LangGraph's Postgres checkpointer persists state
  after each node so a crashed run can resume from its last completed node.
* **Traces**: every LLM call, tool call, guard decision and error is written to
  `agent_trace_steps` with timings and token usage; the UI polls the run and renders
  progress live.
* Runs execute in a Celery worker; the API returns a run ID immediately.

---

## 5. Outreach generation

* Inputs: lead, company facts, latest score + signals, playbook, user-supplied product
  info, email type (cold, follow-up, meeting request, product intro, re-engagement),
  tone.
* Output schema: subject, body, `personalization_facts` (each fact with the source field
  it came from), and a short rationale.
* A deterministic **grounding check** verifies every cited fact exists in the supplied
  context and flags drafts that only use name/company (the "generic email" case).
* Users can edit, regenerate (new version linked to the parent), change tone, copy,
  save and approve. Nothing is ever sent — there is no email transport in the system.

---

## 6. Human-in-the-loop approvals

`pending_approval → approved → executed | failed`, or `pending_approval → rejected`
(terminal). Each action type has a payload schema and an executor in the service layer.
Approve + execute happens in one transaction with a row lock; rejecting is final. The
audit log records the proposal, the AI explanation, the decision, the decider, timing
and execution result. Managers/admins approve; sales reps can approve actions that only
touch their own leads.

---

## 7. Evaluation framework

* **Dataset**: ≥100 (target 120) synthetic labeled leads in `datasets/eval/leads.json`,
  generated by a documented script from a written target customer profile. Labels
  depend on firmographics *and* on buying-need signals that appear only in free-text
  descriptions, plus hand-written edge cases (ambiguous titles, missing fields,
  prompt-injection text). This is deliberate: if labels were a pure function of the
  rule criteria, the rules baseline would win by construction and the comparison would
  be meaningless. The generator and labeling rules are committed so anyone can audit
  them.
* **Scoring suite**: rules-only baseline vs AI-only vs hybrid → precision, recall, F1,
  confusion matrix, calibration (reliability bins + Brier score on score/100).
* **Outreach suite**: deterministic checks (grounding, fact coverage, placeholder leaks,
  length) + LLM-as-judge rubric (personalization relevance, factual consistency,
  completeness, tone consistency). Judge bias is noted in the report.
* **Agent suite**: ~15 research objectives with expected outcomes → task completion
  rate, tool-call success rate, mean tool calls, mean latency, mean cost per completed
  task (token usage × configurable price table).
* CLI: `python -m evaluation.run --dataset datasets/eval/leads.json [--suite scoring]`.
  Results are written to `evaluation_runs`/`evaluation_results` and to
  `docs/evaluation/` as JSON + Markdown. **Only numbers from actual runs are published.**

---

## 8. Security and reliability

* Argon2 password hashing; short-lived JWT access tokens; rotating refresh tokens stored
  hashed, delivered in an httpOnly cookie, with reuse detection.
* RBAC via FastAPI dependencies (`admin`, `manager`, `sales_rep`).
* Rate limiting (Redis-backed) on auth and AI endpoints; per-user and per-run LLM call
  budgets.
* CORS allow-list from config; secrets only from environment; `.env.example` committed.
* Structured JSON logging with request IDs propagated to Celery tasks and agent traces.
* `/health/live` and `/health/ready` (DB + Redis checks).
* **Prompt injection**: untrusted content is wrapped in delimited data blocks with a
  system policy stating it is data; a heuristic detector flags instruction-like text
  and records it; tools are allow-listed and schema-validated; the agent has no
  direct-write capability (approvals only); outputs are schema-validated before use.
* CSV import: strict per-row validation with a row-level error report, size limits, and
  neutralisation of spreadsheet formula prefixes on export.

---

## 9. Data

Synthetic data only, generated by a seeded (reproducible) script
(`python -m app.db.seed`): 60 companies across 10 industries, ~400 leads with full
pipeline history, follow-up tasks, a scoring profile and a sales playbook, so the
dashboard is populated on first run.

AI outputs (lead scores, outreach drafts, approval proposals, agent runs) are **not**
seeded: pre-written "AI results" would be fabricated. They are produced by real model
calls once an LLM provider is configured.

The seed also plants two company descriptions and one lead note containing prompt-
injection text, so the safeguards in §8 are exercised on demo data, not only in tests. All domains use the reserved `.example`
TLD so no generated email or website points at a real organisation, and LinkedIn URLs
are left empty rather than fabricated (a made-up profile URL could belong to a real
person). Public datasets of named people/companies were considered and rejected for the
demo for licensing and privacy reasons; this is stated in the README.

---

## 10. Milestones and test gates

Each milestone ends with its tests green and a short report before the next one starts.

| # | Milestone | Gate |
|---|---|---|
| M1 | Scaffold: backend skeleton (config, logging, request IDs, errors, health), Docker Compose (Postgres+pgvector, Redis), Alembic, lint/type tooling | pytest passes; `docker compose up` healthy; `/health/ready` green |
| M2 | ORM models, first migration, seed script | migration up/down round-trip; seed counts; DB tests |
| M3 | Auth + RBAC (JWT, refresh rotation, hashing, rate limits) | auth/role tests incl. expired/revoked/reused tokens |
| M4 | Leads, companies, pipeline, follow-ups APIs; CSV import; bulk ops | API integration tests incl. invalid CSV rows, permission failures |
| M5 | LLM provider abstraction, structured outputs, embeddings, semantic search, injection guard | unit tests: invalid JSON, timeouts, retries, injection fixtures; live smoke test against the chosen provider |
| M6 | Hybrid scoring + scoring profiles + score history | rule tests, weighting/normalisation tests, AI-failure fallback tests, live run |
| M7 | Outreach generation + grounding check | schema/grounding tests, live generation check |
| M8 | Approval system + audit trail | state-machine tests: reject can't execute, double-execute, concurrent approve |
| M9 | LangGraph agent + Celery + traces | tool tests, unauthorized tool, tool failure recovery, limits/timeouts, job retry; live end-to-end run |
| M10 | Evaluation dataset, runners, CLI, report | **actual** evaluation run; results committed |
| M11 | Frontend: 12 pages wired to the real API | type-check, build, component smoke tests |
| M12 | Playwright E2E, GitHub Actions, README with screenshots and real results, full Docker Compose verification | E2E green; CI green locally (act or equivalent); fresh-clone setup works |

**MVP line**: M1–M9 plus the Agent, Leads, Lead Detail, Approval and Dashboard pages is
the minimum that demonstrates the product. Everything in the brief is planned; anything
that ends up incomplete will be listed in the README rather than hidden.

---

## 11. Testing approach

* Unit tests run without network: the LLM provider is replaced by a scripted test
  double **only inside tests** (to reproduce invalid JSON, timeouts, injection, etc.).
  The application itself never ships mock AI responses.
* Integration tests run against a real Postgres (Docker) with a transaction-per-test
  fixture.
* A small set of `@pytest.mark.live_llm` tests hit the configured provider and are
  skipped when no key is configured.

---

## 12. Decisions

1. **LLM provider** — the abstraction speaks the OpenAI-compatible Chat Completions
   API (OpenAI, Groq, OpenRouter, Together, vLLM, Ollama). The API key will be added to
   `.env` later; until then, live-LLM tests are skipped and AI endpoints return a clear
   "provider not configured" error instead of fake output. The published evaluation run
   (M10) needs the key in place.
2. **Embedding model and dimension** — configurable (`EMBEDDING_MODEL`,
   `EMBEDDING_DIM`, default 1536); the vector column dimension is read from config at
   migration time. Lexical (Postgres full-text) search works without embeddings.
3. **Git** — not initialised for now, at the owner's request.
4. **Pacing** — work pauses after each milestone for review and go-ahead.
5. **LLM client (M5)** — the official `openai` SDK pointed at `LLM_BASE_URL`; nothing
   outside `app/ai/provider.py` imports it. Structured output defaults to `json_object`
   (supported by almost every compatible provider) with the schema in the prompt;
   `json_schema` mode is available. Either way, correctness comes from our own Pydantic
   validation plus one repair attempt, not from the provider's guarantees.
6. **Untrusted data in prompts (M5)** — fenced in blocks tagged with a per-request random
   nonce, governed by a fixed system policy, scanned by a pattern detector that is
   regression-tested for zero false positives across the whole demo dataset.
7. **AI spend (M5)** — per-user hourly call budget in Redis that fails closed; token
   usage and cost are tracked per call from configurable prices (0 until set).
8. **Scoring criteria (M6)** — five rule criteria (industry, size, title, purchasing power,
   and geography, added because the profile already defines target markets) plus two AI
   rubric criteria (business need, product fit). Seeded leads get rules-only scores;
   AI-assisted scores only ever come from real model calls.
9. **AI scoring failures (M6)** — provider-side failures degrade a hybrid score to rules
   with `ai_status=unavailable` and the error code; a user's own AI budget being exhausted
   returns 429 instead, so it is never mistaken for a normal result.
10. **Outreach grounding (M7)** — the model cites a source label for every personalised
    fact; a deterministic check verifies each fact against that source, flags figures that
    appear nowhere in the record or playbook, leftover placeholders, and emails personalised
    only by name/company/title. Failing drafts get one retry with the problems spelled out;
    the final draft is always saved with its report rather than silently rewritten.
11. **No fallback emails (M7)** — unlike scoring, outreach has no rules-only fallback: a
    template posing as a personalised email is the failure this feature exists to prevent.
    Drafts awaiting agent approval are read-only until decided in the Approval Center.
12. **Approval execution (M8)** — approve and execute happen in one transaction under a row
    lock (`SELECT ... FOR UPDATE` with a re-read), and only `pending_approval` can be decided.
    Executors run inside a savepoint through the normal services, re-checking permissions as
    the approver and verifying the record hasn't changed since the proposal; domain failures
    mark the request `failed` with the reason, while unexpected errors roll everything back
    and leave it pending. Rejected, executed and failed are all terminal.
13. **Ordering of same-transaction events (M6–M8)** — Postgres `now()` is the transaction
    start time, so stage events and audit entries carry an identity `seq` column, and scores,
    drafts, proposals and audit entries record wall-clock creation time.
14. **Agent design (M9)** — a fixed LangGraph workflow rather than a free-roaming agent: the
    LLM interprets the objective, plans search refinements, ranks leads and summarises,
    but every tool call passes a per-step allow-list and input schema, and write tools only
    create approval requests. Tool failures are retried when transient and otherwise drop
    one item; analysis and summary fall back to deterministic versions when the LLM fails.
15. **Agent durability (M9)** — runs execute in a Celery worker (acks-late, requeued on
    worker loss, retried on infrastructure errors) and LangGraph checkpoints every step to
    Postgres in a separate `langgraph` schema, so a retried job resumes rather than
    restarting. Limits on graph steps, tool calls, LLM calls (including those inside
    tools), wall-clock time, and runs per user end a run cleanly with partial results.
16. **Evaluation data (M10)** — 120 synthetic leads generated from a fixed seed and labelled
    by a written rule over each lead's *true* attributes. Need exists only in description
    text, and some sizes, revenues and industries are hidden from the scorer, so the
    labels cannot be reproduced by the scoring rules themselves. A test pins the committed
    file to the generator output, and the loader rejects labels that disagree with the rule.
17. **Evaluation honesty (M10)** — strategies or suites that need a provider are reported
    and stored as *not run*, never estimated; hybrid items that fell back to rules are
    excluded from hybrid metrics; undefined metrics are `n/a`, not 0; precision and recall
    carry Wilson intervals. The agent suite runs on a separate, freshly migrated database.
    Results and methodology are in `docs/EVALUATION.md`.
18. **Frontend API contract (M11)** — TypeScript types are generated from the backend's
    OpenAPI schema (`npm run gen:api`) and every call goes through `openapi-fetch`, so a
    renamed field or enum value fails the type-check instead of rendering blank. One
    backend endpoint was added for the UI: `GET /dashboard/summary` returns the KPIs and a
    recent-AI-activity feed (agent runs, AI/hybrid scores, drafts and agent proposals; rules
    scores and human-made requests are deliberately not "AI activity").
19. **Browser session (M11)** — the access token lives only in memory; on reload the app
    trades the httpOnly refresh cookie for a new one. Because refresh tokens rotate and a
    reused one revokes the whole family, refreshes are single-flight, and a request that
    gets a 401 retries exactly once after a refresh.
20. **No fake UI (M11)** — every control calls a real endpoint. AI actions (AI score, draft
    generation, agent runs, semantic search) are disabled with the reason shown while no
    provider is configured; the evaluation page shows only stored runs and marks the rest
    "not run". Role-gated actions are hidden from roles the backend would refuse. List
    filters live in the URL and are checked against the allowed values, so a stale link
    falls back to defaults instead of sending a bad filter.
21. **Frontend tooling (M11)** — Vite 8, TypeScript 7 and oxlint. `openapi-typescript` still
    declares a TypeScript 5 peer, so `gen:api` runs it through `npx` with TS 5 rather than
    pinning the project back. A small theme provider (plus a pre-paint script in
    `index.html`) replaces `next-themes`, whose injected script React 19 warns about.
22. **Frontend tests (M11)** — Vitest, Testing Library and msw. Smoke tests render the real
    route tree for every page with a static signed-in user and fixtures typed against the
    generated schema; any request without a handler fails the test. Client tests cover the
    error envelope, single-flight refresh and the 401 retry. The agent run view is tested
    with fixtures because no run can execute until an API key is set. A frontend container
    in Docker Compose is left to M12's full Compose verification.
23. **Serving the frontend (M12)** — the built app runs in an unprivileged nginx container
    that also proxies `/api` on the same origin, so the SameSite=Strict refresh cookie
    needs no CORS. nginx sits alone on a small `edge` network with a fixed address, and the
    API trusts `X-Forwarded-For` only from that address (`FORWARDED_ALLOW_IPS`). Login rate
    limits therefore see real clients rather than one shared proxy IP, while a client that
    connects to the API directly can't forge its address.
24. **End-to-end tests (M12)** — Playwright runs against the full Compose stack, started by
    `scripts/e2e.sh` as a separate Compose project with its own ports, volumes, network and
    generated secrets, so it never touches development data. The stack runs without an AI
    provider so results are deterministic; model calls have their own live tests. Each test
    signs in afresh because refresh tokens rotate and a replayed one ends the session, and
    the stack raises the login rate limits (configurable through Compose) to allow for that.
    Any uncaught page error or console error fails a test.
25. **CI (M12)** — GitHub Actions runs three jobs: backend (ruff, mypy, pytest against
    Postgres and Redis service containers), frontend (type-check, lint, Vitest, build), and
    end-to-end, which calls the same `scripts/e2e.sh` as a local run.
