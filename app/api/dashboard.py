from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.entities import AdminUser, CostReport, UsageMessageReport, Workspace
from app.schemas.dashboard import SummaryItem, TimeseriesPoint
from app.services.time_utils import utc_to_kst

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary", response_model=list[SummaryItem])
def summary(
    from_ts: datetime = Query(alias="from"),
    to_ts: datetime = Query(alias="to"),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: AdminUser = Depends(get_current_user),
) -> list[SummaryItem]:
    from_local = utc_to_kst(from_ts)
    to_local = utc_to_kst(to_ts)

    usage_stmt = (
        select(
            UsageMessageReport.workspace_id,
            func.sum(UsageMessageReport.request_count).label("request_count"),
            func.sum(UsageMessageReport.input_tokens).label("input_tokens"),
            func.sum(UsageMessageReport.output_tokens).label("output_tokens"),
            func.sum(UsageMessageReport.cache_creation_tokens).label("cache_creation_tokens"),
            func.sum(UsageMessageReport.cache_read_tokens).label("cache_read_tokens"),
        )
        .where(UsageMessageReport.date_bucket >= from_local, UsageMessageReport.date_bucket <= to_local)
        .group_by(UsageMessageReport.workspace_id)
    )
    cost_stmt = (
        select(CostReport.workspace_id, func.sum(CostReport.cost_usd).label("cost_usd"))
        .where(CostReport.date_bucket >= from_local, CostReport.date_bucket <= to_local)
        .group_by(CostReport.workspace_id)
    )

    if workspace_id:
        usage_stmt = usage_stmt.where(UsageMessageReport.workspace_id == workspace_id)
        cost_stmt = cost_stmt.where(CostReport.workspace_id == workspace_id)

    usage_rows = {
        row.workspace_id: row for row in db.execute(usage_stmt).all()  # type: ignore[union-attr]
    }
    cost_rows = {row.workspace_id: row.cost_usd or 0.0 for row in db.execute(cost_stmt).all()}

    workspace_stmt = select(Workspace)
    if workspace_id:
        workspace_stmt = workspace_stmt.where(Workspace.id == workspace_id)
    workspaces = db.scalars(workspace_stmt).all()

    items: list[SummaryItem] = []
    for workspace in workspaces:
        usage = usage_rows.get(workspace.id)
        items.append(
            SummaryItem(
                workspace_id=workspace.id,
                workspace_name=workspace.name,
                request_count=int(getattr(usage, "request_count", 0) or 0),
                input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
                output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                cache_creation_tokens=int(getattr(usage, "cache_creation_tokens", 0) or 0),
                cache_read_tokens=int(getattr(usage, "cache_read_tokens", 0) or 0),
                cost_usd=float(cost_rows.get(workspace.id, 0.0)),
            )
        )
    return items


@router.get("/timeseries", response_model=list[TimeseriesPoint])
def timeseries(
    from_ts: datetime = Query(alias="from"),
    to_ts: datetime = Query(alias="to"),
    bucket: str = Query(default="day", pattern="^(hour|day)$"),
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: AdminUser = Depends(get_current_user),
) -> list[TimeseriesPoint]:
    from_local = utc_to_kst(from_ts)
    to_local = utc_to_kst(to_ts)

    bucket_pattern = "%Y-%m-%d %H:00:00" if bucket == "hour" else "%Y-%m-%d 00:00:00"
    bucket_expr = func.strftime(bucket_pattern, UsageMessageReport.date_bucket)
    cost_bucket_expr = func.strftime(bucket_pattern, CostReport.date_bucket)

    usage_stmt = (
        select(
            bucket_expr.label("bucket"),
            UsageMessageReport.workspace_id,
            func.sum(UsageMessageReport.request_count).label("request_count"),
            func.sum(UsageMessageReport.input_tokens).label("input_tokens"),
            func.sum(UsageMessageReport.output_tokens).label("output_tokens"),
        )
        .where(UsageMessageReport.date_bucket >= from_local, UsageMessageReport.date_bucket <= to_local)
        .group_by("bucket", UsageMessageReport.workspace_id)
        .order_by("bucket")
    )
    cost_stmt = (
        select(
            cost_bucket_expr.label("bucket"),
            CostReport.workspace_id,
            func.sum(CostReport.cost_usd).label("cost_usd"),
        )
        .where(CostReport.date_bucket >= from_local, CostReport.date_bucket <= to_local)
        .group_by("bucket", CostReport.workspace_id)
    )

    if workspace_id:
        usage_stmt = usage_stmt.where(UsageMessageReport.workspace_id == workspace_id)
        cost_stmt = cost_stmt.where(CostReport.workspace_id == workspace_id)

    usage_rows = db.execute(usage_stmt).all()
    cost_rows = db.execute(cost_stmt).all()
    cost_map = {(row.workspace_id, row.bucket): float(row.cost_usd or 0.0) for row in cost_rows}

    points: list[TimeseriesPoint] = []
    for row in usage_rows:
        bucket_time = datetime.fromisoformat(f"{row.bucket}+09:00")
        points.append(
            TimeseriesPoint(
                bucket=bucket_time,
                workspace_id=row.workspace_id,
                request_count=int(row.request_count or 0),
                input_tokens=int(row.input_tokens or 0),
                output_tokens=int(row.output_tokens or 0),
                cost_usd=cost_map.get((row.workspace_id, row.bucket), 0.0),
            )
        )
    return points
