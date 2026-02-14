from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.entities import ApiKey, AdminUser, SyncJob, Workspace
from app.schemas.common import ApiKeyOut, SyncJobOut, WorkspaceOut
from app.services.sync_service import run_sync

router = APIRouter(tags=["meta"])


@router.get("/workspaces", response_model=list[WorkspaceOut])
def list_workspaces(
    db: Session = Depends(get_db), _: AdminUser = Depends(get_current_user)
) -> list[WorkspaceOut]:
    rows = db.scalars(select(Workspace).order_by(Workspace.name)).all()
    return [WorkspaceOut.model_validate(x, from_attributes=True) for x in rows]


@router.get("/api-keys", response_model=list[ApiKeyOut])
def list_api_keys(
    workspace_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: AdminUser = Depends(get_current_user),
) -> list[ApiKeyOut]:
    stmt = select(ApiKey)
    if workspace_id:
        stmt = stmt.where(ApiKey.workspace_id == workspace_id)
    rows = db.scalars(stmt.order_by(ApiKey.name)).all()
    return [ApiKeyOut.model_validate(x, from_attributes=True) for x in rows]


@router.post("/sync/run", response_model=SyncJobOut)
def trigger_sync(
    db: Session = Depends(get_db), _: AdminUser = Depends(get_current_user)
) -> SyncJobOut:
    job = run_sync(db)
    return SyncJobOut.model_validate(job, from_attributes=True)


@router.get("/sync/jobs", response_model=list[SyncJobOut])
def list_sync_jobs(
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    _: AdminUser = Depends(get_current_user),
) -> list[SyncJobOut]:
    rows = db.scalars(select(SyncJob).order_by(SyncJob.id.desc()).limit(limit)).all()
    return [SyncJobOut.model_validate(x, from_attributes=True) for x in rows]
