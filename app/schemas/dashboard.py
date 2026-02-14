from datetime import datetime

from pydantic import BaseModel


class SummaryItem(BaseModel):
    workspace_id: str
    workspace_name: str
    request_count: int
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int
    cache_read_tokens: int
    cost_usd: float


class TimeseriesPoint(BaseModel):
    bucket: datetime
    workspace_id: str
    request_count: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
