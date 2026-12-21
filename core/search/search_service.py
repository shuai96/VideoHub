"""搜索服务：ddgr 主源 + Bing 降级，去重 + 多平台混合排序。"""
from __future__ import annotations

import logging

from app.config import settings
from core.models import ResultCategory, SearchResult
from core.search.bing_provider import BingProvider
from core.search.ddgr_provider import DDGRProvider, DDGRUnavailableError

logger = logging.getLogger(__name__)

_CATEGORY_WEIGHT = {
    ResultCategory.WORK: 0, ResultCategory.COLLECTION: 1,
    ResultCategory.RESOURCE: 2, ResultCategory.INFO: 3,
}
_PLATFORM_ORDER = [
    "bilibili", "tencent", "youtube", "iqiyi", "youku", "mgtv",
    "sogou", "baidu", "other",
]


class SearchService:
    def __init__(self, force_fallback: bool = False) -> None:
        self.ddgr = DDGRProvider()
        self.bing = BingProvider()
        self.force_fallback = force_fallback

    def search(self, query: str) -> list[SearchResult]:
        results: list[SearchResult] = []
        if not self.force_fallback:
            try:
                results = self.ddgr.search(query)
                logger.info("ddgr 返回 %d 条", len(results))
            except DDGRUnavailableError as exc:
                logger.warning("ddgr 不可用，切换降级源：%s", exc)
        if not results and settings.fallback_search_enabled:
            results = self.bing.search(query)
        return self.mixed_sort(self.deduplicate(results))

    @staticmethod
    def deduplicate(results: list[SearchResult]) -> list[SearchResult]:
        from urllib.parse import urlparse

        seen: dict[str, SearchResult] = {}
        for r in results:
            p = urlparse(r.url)
            key = f"{p.scheme}://{p.netloc}{p.path}".rstrip("/")
            if key not in seen or len(r.snippet) > len(seen[key].snippet):
                seen[key] = r
        return list(seen.values())

    @staticmethod
    def mixed_sort(results: list[SearchResult]) -> list[SearchResult]:
        def rank(r: SearchResult):
            try:
                p = _PLATFORM_ORDER.index(r.platform.value)
            except ValueError:
                p = len(_PLATFORM_ORDER)
            return (_CATEGORY_WEIGHT.get(r.category, 9), p, r.title)
        return sorted(results, key=rank)
