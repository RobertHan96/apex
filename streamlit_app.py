from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import verify_password
from app.db.session import SessionLocal
from app.models.entities import AdminUser, CostReport, SyncJob, UsageMessageReport, Workspace
from app.services.sync_service import run_sync

settings = get_settings()
KST = ZoneInfo(settings.timezone_name)


def _to_day_start(dt) -> datetime:
    return datetime.combine(_coerce_date(dt), time.min, tzinfo=KST)


def _to_day_end(dt) -> datetime:
    return datetime.combine(_coerce_date(dt), time.max, tzinfo=KST)


def _coerce_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (tuple, list)) and value:
        return _coerce_date(value[0])
    raise TypeError(f"Unsupported date value: {type(value)}")


def _normalize_date_range(value) -> tuple[date, date]:
    if isinstance(value, (tuple, list)):
        if len(value) == 0:
            today = datetime.now(KST).date()
            return today, today
        if len(value) == 1:
            one = _coerce_date(value[0])
            return one, one
        return _coerce_date(value[0]), _coerce_date(value[1])
    one = _coerce_date(value)
    return one, one


def _current_login_state() -> bool:
    return bool(st.session_state.get("is_logged_in"))


def _login_view() -> None:
    st.title("Claude Usage Dashboard")
    st.caption("Streamlit edition (no frontend build)")
    with st.form("login-form", clear_on_submit=False):
        username = st.text_input("Username", value="admin")
        password = st.text_input("Password", type="password", value="admin123!")
        submitted = st.form_submit_button("Login", width="stretch")
        if not submitted:
            return

        with SessionLocal() as db:
            user = db.scalar(select(AdminUser).where(AdminUser.username == username))
            if not user or not verify_password(password, user.password_hash):
                st.error("Invalid credentials")
                return
        st.session_state["is_logged_in"] = True
        st.session_state["username"] = username
        st.rerun()


def _query_workspaces(db) -> list[Workspace]:
    return db.scalars(select(Workspace).order_by(Workspace.name.asc())).all()


def _query_summary(db, from_ts: datetime, to_ts: datetime, workspace_id: str | None):
    usage_stmt = (
        select(
            UsageMessageReport.workspace_id,
            func.sum(UsageMessageReport.request_count).label("request_count"),
            func.sum(UsageMessageReport.input_tokens).label("input_tokens"),
            func.sum(UsageMessageReport.output_tokens).label("output_tokens"),
            func.sum(UsageMessageReport.cache_creation_tokens).label("cache_creation_tokens"),
            func.sum(UsageMessageReport.cache_read_tokens).label("cache_read_tokens"),
        )
        .where(UsageMessageReport.date_bucket >= from_ts, UsageMessageReport.date_bucket <= to_ts)
        .group_by(UsageMessageReport.workspace_id)
    )
    cost_stmt = (
        select(CostReport.workspace_id, func.sum(CostReport.cost_usd).label("cost_usd"))
        .where(CostReport.date_bucket >= from_ts, CostReport.date_bucket <= to_ts)
        .group_by(CostReport.workspace_id)
    )
    if workspace_id:
        usage_stmt = usage_stmt.where(UsageMessageReport.workspace_id == workspace_id)
        cost_stmt = cost_stmt.where(CostReport.workspace_id == workspace_id)

    usage_rows = {row.workspace_id: row for row in db.execute(usage_stmt).all()}
    cost_rows = {row.workspace_id: float(row.cost_usd or 0.0) for row in db.execute(cost_stmt).all()}

    workspace_stmt = select(Workspace)
    if workspace_id:
        workspace_stmt = workspace_stmt.where(Workspace.id == workspace_id)
    workspaces = db.scalars(workspace_stmt).all()

    items = []
    for workspace in workspaces:
        usage = usage_rows.get(workspace.id)
        items.append(
            {
                "workspace_id": workspace.id,
                "workspace_name": workspace.name,
                "request_count": int(getattr(usage, "request_count", 0) or 0),
                "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
                "cache_creation_tokens": int(getattr(usage, "cache_creation_tokens", 0) or 0),
                "cache_read_tokens": int(getattr(usage, "cache_read_tokens", 0) or 0),
                "cost_usd": float(cost_rows.get(workspace.id, 0.0)),
            }
        )
    return items


def _query_timeseries(db, from_ts: datetime, to_ts: datetime, workspace_id: str | None, bucket: str):
    bucket_pattern = "%Y-%m-%d %H:00:00" if bucket == "hour" else "%Y-%m-%d 00:00:00"
    usage_bucket_expr = func.strftime(bucket_pattern, UsageMessageReport.date_bucket)
    cost_bucket_expr = func.strftime(bucket_pattern, CostReport.date_bucket)

    usage_stmt = (
        select(
            usage_bucket_expr.label("bucket"),
            UsageMessageReport.workspace_id,
            func.sum(UsageMessageReport.request_count).label("request_count"),
            func.sum(UsageMessageReport.input_tokens).label("input_tokens"),
            func.sum(UsageMessageReport.output_tokens).label("output_tokens"),
        )
        .where(UsageMessageReport.date_bucket >= from_ts, UsageMessageReport.date_bucket <= to_ts)
        .group_by("bucket", UsageMessageReport.workspace_id)
        .order_by("bucket")
    )
    cost_stmt = (
        select(
            cost_bucket_expr.label("bucket"),
            CostReport.workspace_id,
            func.sum(CostReport.cost_usd).label("cost_usd"),
        )
        .where(CostReport.date_bucket >= from_ts, CostReport.date_bucket <= to_ts)
        .group_by("bucket", CostReport.workspace_id)
    )
    if workspace_id:
        usage_stmt = usage_stmt.where(UsageMessageReport.workspace_id == workspace_id)
        cost_stmt = cost_stmt.where(CostReport.workspace_id == workspace_id)

    usage_rows = db.execute(usage_stmt).all()
    cost_map = {(row.workspace_id, row.bucket): float(row.cost_usd or 0.0) for row in db.execute(cost_stmt).all()}

    rows = []
    for row in usage_rows:
        bucket_time = datetime.fromisoformat(f"{row.bucket}+09:00")
        rows.append(
            {
                "bucket": bucket_time,
                "workspace_id": row.workspace_id,
                "request_count": int(row.request_count or 0),
                "input_tokens": int(row.input_tokens or 0),
                "output_tokens": int(row.output_tokens or 0),
                "cost_usd": cost_map.get((row.workspace_id, row.bucket), 0.0),
            }
        )
    return rows


def _query_sync_jobs(db, limit: int = 20):
    rows = db.scalars(select(SyncJob).order_by(SyncJob.id.desc()).limit(limit)).all()
    return [
        {
            "id": row.id,
            "status": row.status,
            "rows_upserted": row.rows_upserted,
            "started_at": row.started_at,
            "ended_at": row.ended_at,
            "error": row.error,
        }
        for row in rows
    ]


def _sync_now(from_ts: datetime, to_ts: datetime) -> None:
    with SessionLocal() as db:
        run_sync(db, force_start=from_ts.astimezone(UTC), force_end=to_ts.astimezone(UTC))


def _build_chart_frame(
    ts_df: pd.DataFrame, from_ts: datetime, to_ts: datetime, bucket: str
) -> pd.DataFrame:
    if ts_df.empty:
        return ts_df

    metric_columns = ["input_tokens", "output_tokens", "request_count", "cost_usd"]
    freq = "h" if bucket == "hour" else "d"
    start = from_ts.replace(minute=0, second=0, microsecond=0)
    end = to_ts.replace(minute=0, second=0, microsecond=0)
    if bucket == "day":
        start = start.replace(hour=0)
        end = end.replace(hour=0)

    full_index = pd.date_range(start=start, end=end, freq=freq)
    frame = ts_df.set_index("bucket")[metric_columns]
    frame = frame.reindex(full_index, fill_value=0)
    frame.index.name = "bucket"
    return frame


def _render_dashboard() -> None:
    st.set_page_config(page_title="Claude Usage Dashboard", page_icon=":bar_chart:", layout="wide")
    st.title("Claude Usage Dashboard")

    with SessionLocal() as db:
        workspace_rows = _query_workspaces(db)
        workspace_options = [("ALL", "All Workspaces")] + [(row.id, row.name) for row in workspace_rows]

    with st.sidebar:
        st.header("Filters")
        id_to_name = {wid: name for wid, name in workspace_options}
        selected_workspace_id = st.selectbox(
            "Workspace",
            options=[wid for wid, _ in workspace_options],
            format_func=lambda wid: id_to_name[wid],
        )
        selected_workspace = None if selected_workspace_id == "ALL" else selected_workspace_id

        today = datetime.now(KST).date()
        default_start = today - timedelta(days=7)
        selected_dates = st.date_input("Date range", value=(default_start, today))
        date_from, date_to = _normalize_date_range(selected_dates)

        bucket = st.radio("Bucket", options=["day", "hour"], horizontal=True)
        if st.button("Sync selected range", type="primary", width="stretch"):
            with st.spinner("Syncing from Anthropic..."):
                try:
                    from_ts_for_sync = _to_day_start(date_from)
                    to_ts_for_sync = _to_day_end(date_to)
                    _sync_now(from_ts_for_sync, to_ts_for_sync)
                    st.success("Sync completed")
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Sync failed: {exc}")

    from_ts = _to_day_start(date_from)
    to_ts = _to_day_end(date_to)

    with SessionLocal() as db:
        summary_items = _query_summary(db, from_ts, to_ts, selected_workspace)
        timeseries_rows = _query_timeseries(db, from_ts, to_ts, selected_workspace, bucket)
        job_rows = _query_sync_jobs(db)

    summary_df = pd.DataFrame(summary_items)
    if summary_df.empty:
        st.warning("No data available for selected range. Run Sync or widen date range.")
    else:
        top_cols = st.columns(4)
        top_cols[0].metric("Total Requests", f"{int(summary_df['request_count'].sum()):,}")
        top_cols[1].metric("Input Tokens", f"{int(summary_df['input_tokens'].sum()):,}")
        top_cols[2].metric("Output Tokens", f"{int(summary_df['output_tokens'].sum()):,}")
        top_cols[3].metric("Cost (USD)", f"${summary_df['cost_usd'].sum():,.4f}")

        st.subheader("Workspace Summary")
        st.dataframe(summary_df, width="stretch", hide_index=True)

    ts_df = pd.DataFrame(timeseries_rows)
    if not ts_df.empty:
        if selected_workspace is None:
            ts_df = (
                ts_df.groupby("bucket", as_index=False)[
                    ["request_count", "input_tokens", "output_tokens", "cost_usd"]
                ]
                .sum()
                .sort_values("bucket")
            )
        else:
            ts_df = ts_df.sort_values("bucket")

        chart_df = _build_chart_frame(ts_df, from_ts, to_ts, bucket)
        st.subheader("Usage Trend")
        st.line_chart(chart_df[["input_tokens", "output_tokens", "request_count"]], width="stretch")
        st.subheader("Cost Trend (USD)")
        st.line_chart(chart_df[["cost_usd"]], width="stretch")
    else:
        st.info("No timeseries data for selected range.")

    st.subheader("Recent Sync Jobs")
    st.dataframe(pd.DataFrame(job_rows), width="stretch", hide_index=True)


if _current_login_state():
    _render_dashboard()
else:
    _login_view()
