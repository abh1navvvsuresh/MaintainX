# Architecture

## System overview

```mermaid
flowchart LR
  subgraph Client
    UI[Next.js web app]
  end
  subgraph API[FastAPI]
    REST[REST + WebSocket API]
    SVC[Services and repositories]
    AG[LangGraph agent workflow]
    RAG[Retrieval pipeline]
    INF[Model inference]
  end
  subgraph Data
    PG[(PostgreSQL + TimescaleDB)]
    RS[(Redis Streams)]
    QD[(Qdrant)]
    ML[(MLflow registry)]
  end
  SIM[Telemetry simulator] --> RS
  RS --> REST
  UI -- "/api proxied, httpOnly cookie" --> REST
  REST --> SVC --> PG
  SVC --> INF --> ML
  INF -- "risk over threshold" --> AG
  AG --> RAG --> QD
  AG --> SVC
  AG -- "pause for approval" --> UI
```

Solid today: UI, REST and WebSocket, services, PostgreSQL/SQLite, the simulator, the stream bus, model inference and MLflow. Retrieval and Qdrant are built. Not built yet: the agent workflow. Everything else is designed and has
its tables in place, and is delivered in the phase noted below.

### Live telemetry path

`Simulator -> TelemetryBus -> ingest -> database + WebSocket`. The producer and the ingest
consumer only meet through the bus (`app/telemetry/bus.py`), which is Redis Streams with a
consumer group when `REDIS_URL` is set and an in-process queue otherwise. Real gateways
could write to the same stream without changing ingest. Ingest computes residuals, runs
threshold rules and the simulator models, stores readings, anomalies, predictions and
deduplicated alerts, then fans out to WebSocket subscribers. The browser opens the socket
directly to the API using a 60-second single-purpose ticket fetched through the
cookie-authenticated proxy.

### Retrieval path

`Upload -> validate -> parse into headed sections -> chunk -> store passages in SQL ->
embed into Qdrant`. A query runs dense search (Qdrant) and BM25 keyword search side by
side, fuses the two rankings with Reciprocal Rank Fusion, and reranks the fused pool with
a cross-encoder. Passage text and citation metadata (document, section, page) live in
SQL; Qdrant holds only vectors and filter fields. A citation is therefore always a
pointer to stored text. Retrieved text is treated as data and never as instructions.

### Request path

The browser only talks to the Next.js origin. `next.config.ts` rewrites `/api/*` to
FastAPI, so the session cookie is same-origin, `httpOnly` and never visible to JavaScript.
Every API query is scoped to the caller's `organization_id`.

### Data honesty rules (enforced in code)

- `sensor_readings.source` and `maintenance_records.source` record where a row came from
  (`simulated`, `dataset:<name>`, `live`). The UI renders a badge from that value.
- Health score, failure probability and RUL are read only from the `predictions` table,
  which is written only by a registered `model_versions` row. With no model, the API
  returns `null` and `models_available: false`; a test asserts this.

Agent rules (see [AGENT_WORKFLOW.md](AGENT_WORKFLOW.md)):

- AI-originated work orders are created with `approval_status = "pending_approval"` and
  cannot move to execution without an `approval_records` row from an engineer.
- Retrieved documents are treated as untrusted data: they are passed to agents as quoted
  context, never as instructions.

## Folder structure

```
backend/
  app/
    api/            routes.py (Phase 1), deps.py; one router module per domain later
    core/           config, security, errors, logging
    database/       engine, session, declarative base, UTC datetime type
    models/         org.py, assets.py, operations.py
    schemas/        Pydantic request and response models
    repositories/   query logic
    services/       business logic composing repositories
    telemetry/      equipment profiles; simulator and stream consumers (Phase 3)
    ml/             datasets, features, training, inference, explainability (Phase 2)
    rag/            ingestion, chunking, retrieval, reranking (Phase 4)
    agents/         LangGraph graph, agent nodes, tools, LLM providers, checkpointer
    workers/        background jobs (Phase 3+)
    seed.py
  alembic/          migrations
  tests/
frontend/
  src/
    app/            routes: login and every page under (app)/
    components/     layout, common, charts, dashboard, fleet, machines, live, knowledge,
                    agents, maintenance, admin, ui (shadcn)
    *.test.ts(x)    Vitest unit tests next to the code
  e2e/              Playwright end-to-end tests
    hooks/          use-auth (useRole), use-api, use-hydrated, use-telemetry-socket
    lib/            api client, formatting, navigation
    stores/         UI state
    types/          API types mirroring backend schemas
docs/
```

## Database schema

```mermaid
erDiagram
  organizations ||--o{ facilities : has
  organizations ||--o{ users : employs
  organizations ||--o{ machines : owns
  facilities ||--o{ machines : houses
  machines ||--o{ components : contains
  machines ||--o{ sensor_readings : emits
  machines ||--o{ predictions : scored_by
  machines ||--o{ anomalies : shows
  machines ||--o{ alerts : raises
  machines ||--o{ work_orders : needs
  machines ||--o{ maintenance_records : history
  model_versions ||--o{ predictions : produces
  model_versions ||--o{ anomalies : detects
  predictions ||--o{ alerts : triggers
  alerts ||--o{ agent_executions : starts
  agent_executions ||--o{ agent_messages : logs
  agent_executions ||--o{ work_orders : drafts
  work_orders ||--o{ approval_records : reviewed_by
  work_orders ||--o{ maintenance_records : closes
  technicians ||--o{ work_orders : assigned
  users ||--o{ approval_records : decides
  users ||--o{ audit_logs : acts
  organizations ||--o{ documents : stores
  organizations ||--o{ spare_parts : stocks
```

Notes:
- `sensor_readings` has the composite primary key `(machine_id, ts)` and becomes a
  TimescaleDB hypertable on PostgreSQL (7-day chunks). On SQLite it is a plain table.
- Status-like columns are strings validated in the schema layer, not database enums, so
  adding a state never needs a migration.
- JSON columns hold structured payloads whose shape evolves (SHAP values, repair steps,
  citations, agent payloads).
- Document chunks and embeddings live in Qdrant; `documents` holds only metadata.

## Roles

| Capability | Admin | Ops manager | Engineer | Technician | Viewer |
|---|---|---|---|---|---|
| View dashboards, fleet, machines | yes | yes | yes | yes | yes |
| Create and edit machines | yes | yes | no | no | no |
| Control the simulator, start investigations, create work orders | yes | yes | yes | no | no |
| Approve, reject or revise diagnoses and work orders | yes | no | yes | no | no |
| Start and complete work orders | yes | yes | yes | yes | no |
| Adjust spare-part stock, manage technicians | yes | yes | no | no | no |
| Manage users and runtime settings | yes | no | no | no | no |

## What runs without paid API keys

| Component | Local, free | Needs a key or service |
|---|---|---|
| API, database, web app | yes (SQLite or Docker PostgreSQL) | |
| Datasets (C-MAPSS, AI4I, Azure PdM) | yes, public downloads (Azure PdM via Kaggle account) | |
| XGBoost, LSTM, temporal CNN, SHAP, MLflow | yes; a 4 GB GPU is enough, CPU also works | |
| Embeddings and reranking (Sentence Transformers) | yes, local models | |
| Qdrant | yes, embedded local mode or Docker | |
| LangGraph workflow and checkpointing | yes | |
| LLM calls for agents and copilot | a local model via Ollama works but is weaker | hosted LLM API key for good quality |
| Langfuse tracing | self-hosted via Docker | or a cloud account |

Without an LLM key the agent workflow runs in a clearly labelled demo mode: retrieval,
telemetry analysis and the graph itself are real, and the language steps use deterministic
templates over the retrieved evidence.

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Scope: about 35 pages and 7 subsystems | Many shallow pages instead of a few strong ones | Build the alert-to-work-order path end to end first; analytics and admin pages last |
| Windows path length | Python packages fail to import in a deep project folder | Keep the project in a short path; documented in the README |
| Docker not installed on the dev machine | Compose stack and PostgreSQL path stay unverified | Local SQLite mode for development; verify Compose once Docker is available |
| Next.js 16 conventions are new | Build breaks from stale patterns | Read the bundled docs in `node_modules/next/dist/docs` before using an API |
| LLM cost and latency | Agent runs are slow or expensive | Provider abstraction, small model for triage, cached retrieval, demo mode without a key |
| Simulated telemetry vs benchmark models | A model trained on C-MAPSS says nothing valid about a simulated pump | Score only machines whose telemetry replays the dataset the model was trained on; label the rest as unscored |
| Evaluation leakage | Inflated RUL metrics | Split by engine unit, fit scalers on training units only, use the published test split |
| Prompt injection through uploaded manuals | An agent follows text inside a document | Documents enter prompts as quoted data; the critic checks claims against citations; no agent can execute a repair |

## Roadmap

All seven phases are built: foundation; data and ML; real-time telemetry; RAG; agents;
maintenance operations and analytics; production readiness (tests, rate limiting,
metrics, drift, retention, Docker). What is verified and what is not is tracked in
[BUILD_STATUS.md](../BUILD_STATUS.md).
