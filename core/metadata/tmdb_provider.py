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
    """TMDb v3 API 的同步适配器，只读作品目录和作品详情。"""

    name = "tmdb"

    def __init__(self, token: str | None = None) -> None:
        """优先采用显式传入的 token；未传入时才读取应用密钥配置。"""
        self.token = token if token is not None else get_tmdb_access_token()
        self.timeout = httpx.Timeout(settings.metadata_timeout)

    @property
    def is_configured(self) -> bool:
        return bool(self.token)

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """发起单次 JSON GET；未配置凭据时不创建客户端或发送请求。"""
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

    def discover(self, category: str = "all", *, latest: bool = False,
                 limit: int = 8) -> list[dict[str, Any]]:
        """读取热门/最新影视目录；无 Token 时返回空列表，不构造演示数据。"""
        if not self.is_configured:
            return []
        if latest:
            paths = ["/movie/now_playing", "/tv/on_the_air"]
            params = {"language": "zh-CN", "page": 1}
            payloads = [(path, self._get(path, params)) for path in paths]
        elif category == "movie":
            payloads = [("/discover/movie", self._get(
                "/discover/movie", {"sort_by": "popularity.desc", "language": "zh-CN"}
            ))]
        elif category == "series":
            payloads = [("/discover/tv", self._get(
                "/discover/tv", {"sort_by": "popularity.desc", "language": "zh-CN"}
            ))]
        elif category == "anime":
            payloads = [("/discover/tv", self._get(
                "/discover/tv", {"with_genres": "16", "with_original_language": "ja",
                                 "sort_by": "popularity.desc", "language": "zh-CN"}
            ))]
        elif category == "variety":
            payloads = [("/discover/tv", self._get(
                "/discover/tv", {"with_genres": "10764", "sort_by": "popularity.desc",
                                 "language": "zh-CN"}
            ))]
        else:
            payloads = [("/trending/all/week", self._get(
                "/trending/all/week", {"language": "zh-CN"}
            ))]
        normalized: list[dict[str, Any]] = []
        for path, payload in payloads:
            for item in payload.get("results", []):
                media_type = item.get("media_type") or (
                    "movie" if "/movie/" in path or path == "/discover/movie" else "tv"
                )
                title = item.get("title") or item.get("name") or ""
                if not title:
                    continue
                date_value = item.get("release_date") or item.get("first_air_date") or ""
                normalized.append({
                    "id": item.get("id"),
                    "title": title,
                    "year": date_value[:4] if isinstance(date_value, str) else "",
                    "media_type": media_type,
                    "poster_url": f"https://image.tmdb.org/t/p/w342{item['poster_path']}"
                                  if item.get("poster_path") else "",
                })
        return normalized[:max(1, min(limit, 20))]

    def details(self, media_type: str, item_id: int) -> dict[str, Any]:
        """读取单个电影或电视剧详情，并请求附带演职员信息。"""
        if media_type not in {"movie", "tv"}:
            raise ValueError("TMDb media_type must be movie or tv")
        return self._get(f"/{media_type}/{item_id}", {"append_to_response": "credits"})
