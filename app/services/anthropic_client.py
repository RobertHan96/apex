from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.config import get_settings


class AnthropicAdminClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.anthropic_base_url.rstrip("/")
        self.headers = {
            "x-api-key": self.settings.effective_admin_api_key,
            "anthropic-version": self.settings.anthropic_version,
            "content-type": "application/json",
        }

    def _request(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        with httpx.Client(timeout=30) as client:
            response = client.get(
                f"{self.base_url}{path}",
                headers=self.headers,
                params=params or {},
            )
            response.raise_for_status()
            return response.json()

    @staticmethod
    def _as_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC)

    def _iter_paginated(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        cursor_mode: str = "page",
    ) -> Iterator[dict[str, Any]]:
        query = dict(params or {})
        while True:
            payload = self._request(path, query)
            for row in payload.get("data", []):
                yield row

            has_more = bool(payload.get("has_more"))
            if not has_more:
                break
            if cursor_mode == "page":
                next_page = payload.get("next_page") or payload.get("next_page_token")
                if not next_page:
                    break
                query["page"] = next_page
            else:
                next_after_id = payload.get("last_id")
                if not next_after_id:
                    break
                query["after_id"] = next_after_id

    def list_workspaces(self) -> list[dict[str, Any]]:
        return list(self._iter_paginated("/v1/organizations/workspaces", cursor_mode="after_id"))

    def list_api_keys(self) -> list[dict[str, Any]]:
        return list(self._iter_paginated("/v1/organizations/api_keys", cursor_mode="after_id"))

    def list_usage_messages(self, start_utc: datetime, end_utc: datetime) -> list[dict[str, Any]]:
        start_utc = self._as_utc(start_utc)
        end_utc = self._as_utc(end_utc)
        # Usage endpoint is more stable with timezone-aware, second-level timestamps and >=1h window.
        start_utc = start_utc.replace(microsecond=0)
        end_utc = end_utc.replace(microsecond=0)
        if end_utc <= start_utc:
            end_utc = start_utc + timedelta(hours=1)
        if (end_utc - start_utc) < timedelta(hours=1):
            end_utc = start_utc + timedelta(hours=1)
        params = {
            "starting_at": start_utc.isoformat(),
            "ending_at": end_utc.isoformat(),
            "bucket_width": "1h",
            "group_by[]": ["workspace_id", "api_key_id", "model"],
        }
        rows: list[dict[str, Any]] = []
        for bucket in self._iter_paginated("/v1/organizations/usage_report/messages", params):
            bucket_start = bucket.get("bucket_start") or bucket.get("starting_at")
            bucket_end = bucket.get("bucket_end") or bucket.get("ending_at")
            results = bucket.get("results")
            if isinstance(results, list):
                for row in results:
                    normalized = dict(row)
                    normalized.setdefault("bucket_start", bucket_start)
                    normalized.setdefault("bucket_end", bucket_end)
                    rows.append(normalized)
            else:
                rows.append(bucket)
        return rows

    def list_cost_report(self, start_utc: datetime, end_utc: datetime) -> list[dict[str, Any]]:
        start_utc = self._as_utc(start_utc)
        end_utc = self._as_utc(end_utc)
        start_day = start_utc.astimezone(UTC).date()
        end_day = end_utc.astimezone(UTC).date() + timedelta(days=1)
        # Cost report endpoint is daily; querying future/incomplete day can return 400.
        today_utc = datetime.now(UTC).date()
        if end_day > today_utc:
            end_day = today_utc
        if end_day <= start_day:
            return []
        params = {
            "starting_at": f"{start_day.isoformat()}T00:00:00Z",
            "ending_at": f"{end_day.isoformat()}T00:00:00Z",
            "group_by[]": ["workspace_id", "description"],
        }
        rows: list[dict[str, Any]] = []
        for bucket in self._iter_paginated("/v1/organizations/cost_report", params):
            bucket_start = bucket.get("bucket_start") or bucket.get("starting_at")
            bucket_end = bucket.get("bucket_end") or bucket.get("ending_at")
            results = bucket.get("results")
            if isinstance(results, list):
                for row in results:
                    normalized = dict(row)
                    normalized.setdefault("bucket_start", bucket_start)
                    normalized.setdefault("bucket_end", bucket_end)
                    rows.append(normalized)
            else:
                rows.append(bucket)
        return rows
