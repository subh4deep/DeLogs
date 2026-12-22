# DeLogs — AI Production Incident Investigator

Initial monorepo foundation for **DeLogs**. This phase sets up the frontend, backend, environment-based configuration, and local PostgreSQL via Docker Compose. No AI features, log connectors, or incident data are implemented yet.

## Project Structure

```text
DeLogs/
├── .env.example              # PostgreSQL Docker Compose variables
├── .gitignore
├── docker-compose.yml        # Local PostgreSQL service
├── README.md
├── client/                   # React + TypeScript + Vite + Tailwind CSS + Lucide React
│   ├── .env.example
│   ├── package.json
│   └── src/
│       ├── components/       # Reusable UI components
│       ├── layouts/          # Shared application layouts
│       ├── pages/            # Route-level views
│       ├── services/         # API client modules
│       └── types/            # Shared TypeScript types
└── server/                   # Python + FastAPI + SQLAlchemy
    ├── .env.example
    ├── requirements.txt
    └── app/
        ├── main.py           # Modular FastAPI app factory & entry point
        ├── api/              # Router aggregation and route modules
        ├── core/             # Configuration and SQLAlchemy database setup
        ├── models/           # SQLAlchemy ORM models (DeclarativeBase)
        ├── schemas/          # Pydantic request/response schemas
        └── services/         # Application/domain services
```

## Prerequisites

- **Node.js** (v20+ recommended) and **npm**
- **Python** (3.11+ recommended)
- **Docker** and **Docker Compose** (for local PostgreSQL)

## Environment Setup

Copy each `.env.example` file to `.env` and fill in your local values. Never commit `.env` files.

### 1. Root (Docker Compose PostgreSQL)

```powershell
Copy-Item .env.example .env
```

On macOS/Linux:

```bash
cp .env.example .env
```

Update `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` in `.env` as needed.

### 2. Backend (`server/.env`)

```powershell
Copy-Item server\.env.example server\.env
```

On macOS/Linux:

```bash
cp server/.env.example server/.env
```

Set `DATABASE_URL` in `server/.env` to match your root `.env` PostgreSQL values:

```env
DATABASE_URL=postgresql+psycopg://<POSTGRES_USER>:<POSTGRES_PASSWORD>@localhost:<POSTGRES_PORT>/<POSTGRES_DB>
```

No database credentials are hardcoded in source code. If `DATABASE_URL` is left empty, the backend still starts and `/health` reports `"database": "unconfigured"`.

### 3. Frontend (`client/.env`)

```powershell
Copy-Item client\.env.example client\.env
```

On macOS/Linux:

```bash
cp client/.env.example client/.env
```

By default, `VITE_API_BASE_URL` points to `http://localhost:8000`.

## Running Locally

Each component runs independently.

### 1. Start PostgreSQL

From the repository root:

```bash
docker compose up -d
```

Check status:

```bash
docker compose ps
```

Stop PostgreSQL:

```bash
docker compose down
```

### 2. Run the Backend (`server/`)

Create a virtual environment, install dependencies, and start FastAPI with Uvicorn.

**Windows (PowerShell):**

```powershell
cd server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

**macOS / Linux:**

```bash
cd server
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Verify the health endpoint:

```bash
curl http://localhost:8000/health
```

Expected response shape:

```json
{
  "status": "ok",
  "service": "DeLogs API",
  "version": "0.1.0",
  "environment": "development",
  "database": "connected"
}
```

Possible `database` values:
- `connected` — `DATABASE_URL` is set and PostgreSQL answered `SELECT 1`.
- `unavailable` — `DATABASE_URL` is set, but PostgreSQL is unreachable.
- `unconfigured` — `DATABASE_URL` is empty / not set.

### 3. Run the Frontend (`client/`)

In a separate terminal:

```bash
cd client
npm install
npm run dev
```

Open `http://localhost:5173`. The dashboard placeholder queries `GET /health` from `VITE_API_BASE_URL` and displays the live API and database connectivity state.

### Build the Frontend

```bash
cd client
npm run build
```

## Current Scope

- Monorepo foundation (`client/` and `server/`)
- Environment-based configuration with `.env.example` templates
- Docker Compose configuration for local PostgreSQL
- SQLAlchemy engine/session setup (`app/core/database.py`), declarative `Base`, and Alembic migrations
- Log ingestion API (`/api/v1/projects/{project_id}/logs`)
- Deterministic incident detection & grouping engine (`/api/v1/projects/{project_id}/incidents`)
- AI incident investigation engine (`/api/v1/projects/{project_id}/incidents/{incident_id}/investigations`)
- Read-only GitHub repository integration & source context retrieval (`/api/v1/projects/{project_id}/github/repository`)
- AI regression test generation, validation & human review (`/api/v1/projects/{project_id}/incidents/{incident_id}/regression-tests`)
- Isolated Docker regression test execution engine (`/api/v1/projects/{project_id}/incidents/{incident_id}/regression-tests/{test_id}/execute`)
- DeLogs-branded dashboard placeholder connected to `/health`

## Isolated Regression Test Execution

Only human-**`APPROVED`** regression tests can be executed. Execution never runs inside the FastAPI process or directly on the host.

### Architecture

```text
FastAPI API
  -> TestExecutionService (verifies ownership, APPROVED status, runtime)
  -> DockerSandboxRunner (fixed trusted image, stdin payload, strict limits)
  -> Isolated Docker Container (no network, no mounts, non-root, read-only rootfs)
  -> TestExecution record persisted in PostgreSQL
```

### Supported Runtimes & Runner Images

- **Python / pytest** — `server/sandbox/python/Dockerfile` (`python:3.12.8-slim`, `pytest==8.3.4`)
- **JavaScript / Jest** — `server/sandbox/node/Dockerfile` (`node:22.12.0-alpine`, `jest==29.7.0`)
- **TypeScript / Jest** — `server/sandbox/node/Dockerfile` (`node:22.12.0-alpine`, `jest==29.7.0`, `ts-jest==29.2.5`, `typescript==5.7.2`)

Build the trusted runner images locally (requires Docker Desktop / Docker Engine):

```bash
docker build -t delogs-runner-python:0.1.0 server/sandbox/python
docker build -t delogs-runner-node:0.1.0 server/sandbox/node
```

### Security Restrictions & Resource Limits

Each execution launches a fresh ephemeral container with:
- Zero host filesystem mounts (`-v` / `--mount` never used) and zero Docker socket access
- Zero environment secrets passed into the container
- Disabled networking (`--network none`)
- Non-root user (`--user 10001:10001`)
- All Linux capabilities dropped (`--cap-drop ALL`) and `--security-opt no-new-privileges`
- Read-only root filesystem (`--read-only`) with size-bounded `noexec,nosuid,nodev` tmpfs for `/workspace` (16 MB) and `/tmp` (32 MB)
- Configurable CPU (`SANDBOX_CPUS`, default `1.0`), memory & swap (`SANDBOX_MEMORY_MB`, default `256` MB), PID (`SANDBOX_PIDS_LIMIT`, default `64`), timeout (`SANDBOX_TIMEOUT_SECONDS`, default `30`s), and stdout/stderr cap (`SANDBOX_MAX_OUTPUT_BYTES`, default `65536` bytes)
- Unconditional `docker rm -f` cleanup in a `finally` block (including failure and timeout paths)
- If Docker is unavailable, the execution attempt is recorded as `ERROR` and the API returns `503 Service Unavailable` with no host fallback.

### Running Opt-In Docker Integration Tests

```bash
cd server
pytest -m docker tests/test_docker_runner_integration.py
```

### Windows Environment Notes

On Windows hosts where Application Control / Smart App Control blocks unsigned C-extension DLLs:

```powershell
$env:PATH = "C:\Program Files\PostgreSQL\19\bin;" + $env:PATH
$env:PSYCOPG_IMPL = "python"
$env:DISABLE_SQLALCHEMY_CEXT = "1"
```

### Known Limitations

- Docker containers share the host kernel; this is **not** a complete multi-tenant security boundary without microVM/gVisor isolation and a formal security review.
- Execution is synchronous per request (bounded by `SANDBOX_TIMEOUT_SECONDS`); there is no background queue (Redis/Celery) yet.
- Generated tests are passed via stdin as standalone files without mounting the full application repository or installing external packages.
