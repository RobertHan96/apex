from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.dashboard import router as dashboard_router
from app.api.meta import router as meta_router
from app.bootstrap import ensure_admin_user, init_database
from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.services.scheduler import shutdown_scheduler, start_scheduler
from app.services.sync_service import run_sync

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_database(engine)
    with SessionLocal() as db:
        ensure_admin_user(db)
        # Seed recent data quickly on startup for empty DB.
        try:
            run_sync(
                db,
                force_start=datetime.now(UTC) - timedelta(hours=settings.default_sync_lookback_hours),
                force_end=datetime.now(UTC),
            )
        except Exception:
            pass
    start_scheduler()
    yield
    shutdown_scheduler()


app = FastAPI(title=settings.app_name, version=settings.app_version, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(meta_router)
app.include_router(dashboard_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
