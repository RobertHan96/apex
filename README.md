# Claude Usage & Cost Dashboard

Python-only stack: FastAPI + SQLite backend (sync/collector) and Streamlit dashboard UI.

## Requirements
- `uv`
- `node` 18+

## Environment variables (`.env`)
```env
ANTHROPIC_ADMIN_API_KEY=...
# fallback if above is omitted
CLAUDE_API_KEY=...

DASHBOARD_JWT_SECRET=change-this
DASHBOARD_ADMIN_USERNAME=admin
DASHBOARD_ADMIN_PASSWORD=admin123!
```

## Backend setup and run
```bash
uv sync --dev
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Streamlit dashboard run (recommended)
```bash
uv run streamlit run streamlit_app.py
```

## API endpoints
- `POST /auth/login`
- `GET /dashboard/summary?from=...&to=...&workspace_id=...`
- `GET /dashboard/timeseries?from=...&to=...&bucket=hour|day&workspace_id=...`
- `GET /workspaces`
- `GET /api-keys?workspace_id=...`
- `POST /sync/run`
- `GET /sync/jobs`

## Useful checks
```bash
uv run pytest
uv run ruff check .
```
