"""搜索服务：ddgr 主源 + Bing 降级，去重与混合排序。"""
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
    """保留视频页面候选；播放时由 MPV/yt-dlp 负责解析媒体流。"""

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

        # 保留全部维度（作品/资源/合集/资讯）：作品条目供元数据与预期集数识别，
        # 视频页面供解析播放。是否降级只看「有没有视频页面候选」。
        results = self.deduplicate(raw_results)
        if not self.filter_playable(results) and settings.fallback_search_enabled:
            try:
                fallback = self.bing.search(query)
                logger.info("Bing 返回 %d 条候选结果", len(fallback))
                results = self.deduplicate(results + fallback)
            except Exception:
                logger.exception("Bing 降级搜索失败")

        video_count = len(self.filter_playable(results))
        logger.info("搜索结果：%d 条（其中视频页面 %d 条）", len(results), video_count)
        return self.mixed_sort(results)

    def filter_playable(self, results: list[SearchResult]) -> list[SearchResult]:
        """筛选视频页面类型，不以 yt-dlp 是否返回直链作为搜索门槛。

        Bilibili 等站点可能使用 DASH 分离音视频，或需要 MPV 内置
        yt-dlp extractor 才能完成解析。搜索阶段只负责提供页面候选。
        """
        candidates = [
            r for r in results
            if r.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
        ]
        logger.info("保留 %d 条视频页面候选", len(candidates))
        return candidates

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
