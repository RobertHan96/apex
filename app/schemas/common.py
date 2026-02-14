from datetime import datetime

from pydantic import BaseModel


class WorkspaceOut(BaseModel):
    id: str
    name: str
    created_at: datetime
    updated_at: datetime


class ApiKeyOut(BaseModel):
    id: str
    workspace_id: str
    name: str
    status: str | None
    created_at: datetime


class SyncJobOut(BaseModel):
    id: int
    started_at: datetime
    ended_at: datetime | None
    status: str
    error: str | None
    rows_upserted: int
