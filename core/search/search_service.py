"""搜索服务：ddgr 主源 + Bing 降级，去重、可播放性校验与混合排序。"""
from __future__ import annotations

import logging

from app.config import settings
from core.models import ResultCategory, SearchResult
from core.parser.ytdlp_parser import YTDLPParser
from core.search.bing_provider import BingProvider
from core.search.ddgr_provider import DDGRProvider, DDGRUnavailableError

logger = logging.getLogger(__name__)

_CATEGORY_WEIGHT = {
    ResultCategory.COLLECTION: 0, ResultCategory.RESOURCE: 1,
    ResultCategory.WORK: 2, ResultCategory.INFO: 3,
}
_PLATFORM_ORDER = [
    "bilibili", "tencent", "youtube", "iqiyi", "youku", "mgtv",
    "sogou", "baidu", "other",
]


class SearchService:
    """只向 UI 返回 yt-dlp 确认存在可播放媒体直链的搜索结果。"""

    def __init__(self, force_fallback: bool = False,
                 parser: YTDLPParser | None = None) -> None:
        self.ddgr = DDGRProvider()
        self.bing = BingProvider()
        self.parser = parser or YTDLPParser()
        self.force_fallback = force_fallback

    def search(self, query: str) -> list[SearchResult]:
        raw_results: list[SearchResult] = []
        if not self.force_fallback:
            try:
                raw_results = self.ddgr.search(query)
                logger.info("ddgr 返回 %d 条候选结果", len(raw_results))
            except DDGRUnavailableError as exc:
                logger.warning("ddgr 不可用，切换降级源：%s", exc)

        # 先校验 ddgr 结果；如果没有任何可播放结果，再尝试 Bing。
        results = self.filter_playable(self.deduplicate(raw_results))
        if not results and settings.fallback_search_enabled:
            try:
                fallback = self.bing.search(query)
                logger.info("Bing 返回 %d 条候选结果", len(fallback))
                results = self.filter_playable(self.deduplicate(fallback))
            except Exception:
                logger.exception("Bing 降级搜索失败")

        logger.info("可播放搜索结果：%d 条", len(results))
        return self.mixed_sort(results)

    def filter_playable(self, results: list[SearchResult]) -> list[SearchResult]:
        """批量用 yt-dlp 探测结果；无媒体直链、解析失败的网页不展示。"""
        candidates = [
            r for r in results
            if r.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
        ]
        if not candidates:
            logger.info("候选结果中没有支持的视频页面")
            return []

        parsed = self.parser.parse_many([r.url for r in candidates])
        playable_urls = {
            item.url for item in parsed
            if item.playable and item.best_url
        }
        rejected = len(candidates) - len(playable_urls)
        if rejected:
            logger.info("过滤 %d 条无可播放直链的结果", rejected)
        return [r for r in candidates if r.url in playable_urls]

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
