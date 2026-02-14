from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.sync_service import run_sync

scheduler = BackgroundScheduler()


def _sync_job() -> None:
    with SessionLocal() as db:
        try:
            run_sync(db)
        except Exception:
            # Keep scheduler alive even if sync fails.
            pass


def start_scheduler() -> None:
    settings = get_settings()
    if scheduler.running:
        return
    scheduler.add_job(
        _sync_job,
        IntervalTrigger(minutes=settings.sync_interval_minutes),
        id="anthropic_sync",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
