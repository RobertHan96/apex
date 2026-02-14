from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import ApiKey, CostReport, SyncJob, UsageMessageReport, Workspace
from app.services.anthropic_client import AnthropicAdminClient
from app.services.time_utils import parse_iso_datetime, utc_to_kst

_sync_lock = threading.Lock()
DEFAULT_WORKSPACE_ID = "default"
DEFAULT_WORKSPACE_NAME = "Default Workspace"


def _normalized_workspace_id(workspace_id: str | None) -> str:
    if workspace_id and workspace_id.strip():
        return workspace_id
    return DEFAULT_WORKSPACE_ID


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _upsert_workspace_if_missing(db: Session, workspace_id: str, name: str | None = None) -> None:
    values = {
        "id": workspace_id,
        "name": name or (DEFAULT_WORKSPACE_NAME if workspace_id == DEFAULT_WORKSPACE_ID else "Unknown"),
        "updated_at": datetime.now(UTC),
    }
    stmt = insert(Workspace).values(**values).on_conflict_do_nothing(index_elements=["id"])
    db.execute(stmt)


def _upsert_workspaces(db: Session, rows: list[dict[str, Any]]) -> int:
    count = 0
    now = datetime.now(UTC)
    for row in rows:
        wid = _normalized_workspace_id(row.get("id") or row.get("workspace_id"))
        values = {
            "id": wid,
            "name": row.get("name") or (DEFAULT_WORKSPACE_NAME if wid == DEFAULT_WORKSPACE_ID else "Unknown"),
            "updated_at": now,
        }
        stmt = insert(Workspace).values(**values).on_conflict_do_update(
            index_elements=["id"], set_=values
        )
        db.execute(stmt)
        count += 1
    return count


def _upsert_api_keys(db: Session, rows: list[dict[str, Any]]) -> int:
    count = 0
    for row in rows:
        kid = row.get("id") or row.get("api_key_id")
        if not kid:
            continue
        workspace_id = _normalized_workspace_id(row.get("workspace_id"))
        _upsert_workspace_if_missing(db, workspace_id)
        values = {
            "id": kid,
            "workspace_id": workspace_id,
            "name": row.get("name") or row.get("display_name") or kid,
            "status": row.get("status"),
        }
        stmt = insert(ApiKey).values(**values).on_conflict_do_update(
            index_elements=["id"], set_=values
        )
        db.execute(stmt)
        count += 1
    return count


def _extract_bucket_time(payload: dict[str, Any]) -> datetime:
    for key in ("bucket_start", "bucket", "starting_at", "start_time"):
        if key in payload:
            return parse_iso_datetime(payload.get(key))
    return datetime.now(UTC)


def _token_from_row(row: dict[str, Any], *keys: str) -> int:
    for key in keys:
        value = row.get(key)
        if value is not None:
            return int(value or 0)
    return 0


def _cache_creation_tokens_from_row(row: dict[str, Any]) -> int:
    nested = row.get("cache_creation")
    if isinstance(nested, dict):
        return int(nested.get("ephemeral_1h_input_tokens", 0) or 0) + int(
            nested.get("ephemeral_5m_input_tokens", 0) or 0
        )
    return _token_from_row(row, "cache_creation_tokens", "cache_creation_input_tokens")


def _request_count_from_row(row: dict[str, Any]) -> int:
    for key in ("request_count", "requests", "message_count"):
        value = row.get(key)
        if value is not None:
            return int(value or 0)
    return 0


def _cost_usd_from_row(row: dict[str, Any]) -> float:
    if row.get("cost_usd") is not None:
        return float(row.get("cost_usd") or 0.0)
    amount = row.get("amount")
    if amount is not None:
        # Anthropic cost report amount is treated as cents and normalized to USD.
        return float(amount) / 100.0
    return 0.0


def _upsert_usage_rows(db: Session, rows: list[dict[str, Any]]) -> int:
    count = 0
    now = datetime.now(UTC)
    for row in rows:
        workspace_id = _normalized_workspace_id(row.get("workspace_id"))
        _upsert_workspace_if_missing(db, workspace_id)
        source_dt = _extract_bucket_time(row)
        values = {
            "workspace_id": workspace_id,
            "api_key_id": row.get("api_key_id"),
            "model": row.get("model"),
            "date_bucket": utc_to_kst(source_dt),
            "source_ts_utc": source_dt,
            "input_tokens": _token_from_row(row, "input_tokens", "uncached_input_tokens"),
            "output_tokens": _token_from_row(row, "output_tokens"),
            "cache_creation_tokens": _cache_creation_tokens_from_row(row),
            "cache_read_tokens": _token_from_row(row, "cache_read_tokens", "cache_read_input_tokens"),
            "request_count": _request_count_from_row(row),
            "raw_json": json.dumps(row, ensure_ascii=True),
            "synced_at": now,
        }
        stmt = insert(UsageMessageReport).values(**values).on_conflict_do_update(
            index_elements=["workspace_id", "api_key_id", "model", "date_bucket"], set_=values
        )
        db.execute(stmt)
        count += 1
    return count


def _upsert_cost_rows(db: Session, rows: list[dict[str, Any]]) -> int:
    count = 0
    now = datetime.now(UTC)
    for row in rows:
        workspace_id = _normalized_workspace_id(row.get("workspace_id"))
        _upsert_workspace_if_missing(db, workspace_id)
        source_dt = _extract_bucket_time(row)
        values = {
            "workspace_id": workspace_id,
            "api_key_id": row.get("api_key_id"),
            "service": row.get("service") or "claude_api",
            "line_item": row.get("line_item") or row.get("description"),
            "date_bucket": utc_to_kst(source_dt),
            "source_ts_utc": source_dt,
            "cost_usd": _cost_usd_from_row(row),
            "raw_json": json.dumps(row, ensure_ascii=True),
            "synced_at": now,
        }
        stmt = insert(CostReport).values(**values).on_conflict_do_update(
            index_elements=["workspace_id", "api_key_id", "service", "line_item", "date_bucket"],
            set_=values,
        )
        db.execute(stmt)
        count += 1
    return count


def _backfill_cost_rows_from_raw_json(db: Session) -> int:
    rows = db.scalars(select(CostReport)).all()
    updated = 0
    for row in rows:
        try:
            payload = json.loads(row.raw_json)
        except json.JSONDecodeError:
            continue

        expected = row.cost_usd
        if payload.get("cost_usd") is not None:
            expected = float(payload.get("cost_usd") or 0.0)
        elif payload.get("amount") is not None:
            expected = float(payload.get("amount")) / 100.0

        if abs(row.cost_usd - expected) > 1e-12:
            row.cost_usd = expected
            updated += 1
    return updated


def _last_successful_sync_start(db: Session) -> datetime | None:
    stmt: Select[tuple[datetime]] = (
        select(SyncJob.started_at).where(SyncJob.status == "success").order_by(SyncJob.id.desc()).limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def run_sync(db: Session, force_start: datetime | None = None, force_end: datetime | None = None) -> SyncJob:
    if not _sync_lock.acquire(blocking=False):
        raise RuntimeError("Sync is already in progress.")

    now_utc = datetime.now(UTC)
    job = SyncJob(started_at=now_utc, status="running", rows_upserted=0)
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        settings = get_settings()
        client = AnthropicAdminClient()

        sync_start = _ensure_utc(force_start) if force_start else None
        if sync_start is None:
            last_sync = _last_successful_sync_start(db)
            if last_sync is None:
                sync_start = now_utc - timedelta(hours=settings.default_sync_lookback_hours)
            else:
                sync_start = _ensure_utc(last_sync)
        sync_end = _ensure_utc(force_end) if force_end else now_utc
        if sync_end <= sync_start:
            sync_end = sync_start + timedelta(minutes=5)

        rows_written = 0
        rows_written += _upsert_workspaces(db, client.list_workspaces())
        rows_written += _upsert_api_keys(db, client.list_api_keys())
        rows_written += _upsert_usage_rows(db, client.list_usage_messages(sync_start, sync_end))
        rows_written += _upsert_cost_rows(db, client.list_cost_report(sync_start, sync_end))
        rows_written += _backfill_cost_rows_from_raw_json(db)

        job.status = "success"
        job.rows_upserted = rows_written
        job.ended_at = datetime.now(UTC)
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:  # noqa: BLE001
        job.status = "failed"
        job.error = str(exc)
        job.ended_at = datetime.now(UTC)
        db.commit()
        db.refresh(job)
        raise
    finally:
        _sync_lock.release()
