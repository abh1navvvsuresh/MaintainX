# MaintainX AI

**Predict failure. Prevent downtime. Optimize operations.**

An industrial predictive maintenance platform: sensor telemetry, remaining-useful-life
models with SHAP explanations, a retrieval-augmented knowledge base over equipment
manuals, and a LangGraph multi-agent workflow that drafts evidence-backed work orders for
an engineer to approve.

All seven build phases are in place (foundation, machine learning, real-time telemetry,
knowledge base, agents, maintenance operations, production readiness). See
[BUILD_STATUS.md](BUILD_STATUS.md) for exactly what works today and
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design, schema and roadmap.

> Equipment data is either **simulated** or **replayed from a public benchmark**. It is labelled as such in the
> API (`source`) and in the UI. No model metric or prediction is shown until
> a trained model produces it.

## What works today

- Sign-in with five roles (administrator, operations manager, maintenance engineer,
  technician, viewer), httpOnly session cookie, role checks, login rate limiting, audit log
- Executive dashboard driven entirely by API data, with date-range and metric controls
- Fleet overview: search, filters, sorting, pagination, table and grid views
- Machine detail: latest readings, sensor history charts, components, maintenance history
- Seeded demo organization: 3 facilities, 24 machines across 7 equipment types, 48 hours
  of simulated telemetry, maintenance history, technicians, spare parts
- Full relational schema for every later phase (alerts, work orders, documents, agent
  runs, model versions) with Alembic migrations and a TimescaleDB hypertable on PostgreSQL

- Seven trained models (XGBoost, LSTM and temporal CNN for remaining useful life, a failure
  classifier, two anomaly detectors, a fault-category classifier) with measured benchmark
  results, MLflow tracking and SHAP explanations
- Intelligence pages: Model Performance, Failure Predictions, Predictive Analytics,
  Anomaly Detection, Explainability

- Live Monitoring: a telemetry simulator with fault injection streams readings over a
  WebSocket; threshold rules and models raise alerts as faults develop

- Knowledge Base: manuals, fault codes, safety procedures and repair history with hybrid
  search (semantic + keyword + reranking) and a citation on every result

- AI operations: a LangGraph investigation (triage, diagnosis, data analysis, planner,
  critic, scheduler) starts on high and critical alerts, drafts a cited work order and
  pauses for an engineer to approve, reject or send back with feedback; a streaming
  Maintenance Copilot answers questions with sources
- Maintenance operations: work orders with checklists, calendar, technicians, spare parts,
  repair history, analytics (MTBF, MTTR, availability, costs) and CSV export
- Administration: users and roles, runtime settings, model registry, integrations, drift

The agents run in **demo mode by default**: wording is templated from the retrieved
evidence and no language model is called. Set `LLM_PROVIDER=anthropic` and
`ANTHROPIC_API_KEY` to use Claude instead (billed per token; not yet exercised).

## Run locally (no Docker, no API keys)

Requires Python 3.11+ and Node 22+.

```bash
# 1. API
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # macOS/Linux: cp .env.example .env
alembic upgrade head
python -m app.seed
uvicorn app.main:app --port 8000

# 2. Web app (second terminal)
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. Demo accounts are `admin@`, `ops@`, `engineer@`,
`technician@` and `viewer@meridian.example`; they share the `DEMO_USER_PASSWORD` from
`backend/.env`. API docs are at http://localhost:8000/docs.

Local mode uses SQLite, so nothing else needs to be installed.

### Train the models (optional, about 5 minutes on CPU)

```bash
cd backend
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-ml.txt
python -m app.ml.pipeline all
```

This downloads NASA C-MAPSS (12 MB) and AI4I 2020 (0.5 MB), trains and evaluates every
model, scores the six turbofan machines, and trains the models used live on the simulated
machines. Without this step the intelligence pages show
an empty state. Method and caveats: [docs/ML_METHODOLOGY.md](docs/ML_METHODOLOGY.md).

### Enable the knowledge base (optional)

```bash
cd backend
pip install -r requirements-runtime.txt   # retrieval, agents and live scoring
```

Then open **Knowledge Base**; if it is empty, press **Load demo corpus**. The first use
downloads two small language models (about 180 MB). Without these libraries search still
works in keyword-only mode.

### Try the full scenario

Step by step in [docs/DEMO.md](docs/DEMO.md). In short:

#### Live telemetry only

Open **Live Monitoring**, press **Start simulation**, pick a machine, choose **Accelerated
bearing wear** and **Inject fault**. Vibration and temperature climb, the model raises a
"Critical failure risk" alert, and the machine eventually fails. **Reset** returns the
fleet to healthy. Run the API with a single worker: the simulator lives in that process.

> **Windows note:** keep the project in a short path (for example `C:\dev\maintainx`).
> Python packages with long file names fail to load when the project path is deep.

## Run with Docker Compose

```bash
cp .env.example .env     # then change the values
docker compose up --build
```

This starts PostgreSQL with TimescaleDB, Redis, the API (migrates and seeds on start) and
the web app, each with a health check. **The Compose stack has not been run yet** on the
development machine, which has no Docker; treat it as untested until verified.
The API image installs `requirements-runtime.txt`; trained models are not baked in, so
run `docker compose exec backend python -m app.ml.pipeline all` (after installing
`requirements-ml.txt` in the container) for model-based alerts.

## Tests

```bash
cd backend && pytest          # 92 tests: API, ML, telemetry, knowledge base, agents, maintenance
cd backend && ruff check .
cd frontend && npx tsc --noEmit && npm run lint && npm test && npm run build

# End to end, with both servers running (uses installed Microsoft Edge):
cd frontend && E2E_PASSWORD=<DEMO_USER_PASSWORD> npm run test:e2e
```

## Layout

```
backend/    FastAPI app, SQLAlchemy models, Alembic migrations, seed, tests
frontend/   Next.js 16 app (TypeScript, Tailwind 4, shadcn/ui, TanStack Query, Recharts)
docs/       Architecture, ML methodology, agent workflow, demo script
```
