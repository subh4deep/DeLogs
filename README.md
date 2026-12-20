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
- SQLAlchemy engine/session setup (`app/core/database.py`) and declarative `Base`
- FastAPI `GET /health` endpoint with live database connectivity check
- DeLogs-branded dashboard placeholder connected to `/health`
