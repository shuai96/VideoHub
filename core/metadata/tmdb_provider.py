"""TMDb 元数据 Provider。

使用用户自行配置的 Read Access Token；未配置时不发起外部请求。
只查询元数据，不提供影视播放地址。
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings
from app.secrets import get_tmdb_access_token

logger = logging.getLogger(__name__)
_API = "https://api.themoviedb.org/3"


class TMDbProvider:
    name = "tmdb"

    def __init__(self, token: str | None = None) -> None:
        self.token = token if token is not None else get_tmdb_access_token()
        self.timeout = httpx.Timeout(settings.metadata_timeout)

    @property
    def is_configured(self) -> bool:
        return bool(self.token)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self.token:
            return {}
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        with httpx.Client(timeout=self.timeout, follow_redirects=False) as client:
            response = client.get(f"{_API}{path}", headers=headers, params=params or {})
            response.raise_for_status()
            return response.json()

    def search(self, title: str, year: int | None = None) -> list[dict[str, Any]]:
        """电影和电视剧分别检索，避免把同名电影/剧集混为一类。"""
        if not self.is_configured:
            return []
        results: list[dict[str, Any]] = []
        for media_type in ("movie", "tv"):
            params: dict[str, Any] = {"query": title, "include_adult": "false"}
            if year and media_type == "movie":
                params["year"] = year
            if year and media_type == "tv":
                params["first_air_date_year"] = year
            try:
                payload = self._get(f"/search/{media_type}", params)
                for item in payload.get("results", []):
                    item["_media_type"] = media_type
                    results.append(item)
            except httpx.HTTPError:
                logger.exception("TMDb %s 搜索失败", media_type)
        return results

    def details(self, media_type: str, item_id: int) -> dict[str, Any]:
        if media_type not in {"movie", "tv"}:
            raise ValueError("TMDb media_type must be movie or tv")
        return self._get(f"/{media_type}/{item_id}", {"append_to_response": "credits"})
