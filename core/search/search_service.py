"""搜索服务：ddgr 主源 + Bing 降级，去重与混合排序。

search_playable：只展示真实可播放的源。逐页搜索 → yt-dlp 验证 →
无可播放源则翻页继续，直到找到或探测满上限（默认 300 条视频候选，
资讯/作品不计数、不展示）。
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from threading import Event
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlparse

from app.config import settings
from core.models import ParsedResource, ResultCategory, SearchResult
from core.parser.episode_extractor import core_title
from core.parser.ytdlp_parser import YTDLPParser
from core.search.bing_provider import BingProvider
from core.search.ddgr_provider import DDGRProvider, DDGRUnavailableError

logger = logging.getLogger(__name__)

_CATEGORY_WEIGHT = {
    ResultCategory.COLLECTION: 0, ResultCategory.RESOURCE: 1,
    ResultCategory.WORK: 2, ResultCategory.INFO: 3,
}
_PLATFORM_ORDER = [
    "bilibili", "tencent", "youtube", "iqiyi", "youku", "mgtv", "cctv",
    "sogou", "baidu", "other",
]


@dataclass
class PlayableSearchOutcome:
    """可播放验证搜索的结果。

    playable：已验证可播放、供展示的源；
    context：全部原始结果（含作品/资讯，仅内部用于元数据识别，不展示）；
    parsed：验证阶段已解析的资源（详情阶段复用，避免重复解析）。
    """
    playable: list[SearchResult] = field(default_factory=list)
    context: list[SearchResult] = field(default_factory=list)
    parsed: list[ParsedResource] = field(default_factory=list)
    examined: int = 0
    pages: int = 0


def _url_key(url: str) -> str:
    """规范化搜索 URL，但保留真正决定剧集的查询参数。

    例如 B 站多 P 视频的 ?p=2 / ?p=3 是不同剧集，不能像普通
    跟踪参数一样删除；否则整部剧会被误去重成单独一集。
    """
    p = urlparse(url)
    tracking = {"spm", "from", "share_source", "share_medium", "vd_source", "feature"}
    query = [
        (key, value) for key, value in parse_qsl(p.query, keep_blank_values=True)
        if key.lower() not in tracking and not key.lower().startswith("utm_")
    ]
    query.sort()
    suffix = f"?{urlencode(query)}" if query else ""
    return f"{p.scheme}://{p.netloc}{p.path}".rstrip("/") + suffix


class SearchService:
    """保留视频页面候选；播放时由 MPV/yt-dlp 负责解析媒体流。"""

    def __init__(self, force_fallback: bool = False,
                 parser: YTDLPParser | None = None) -> None:
        self.ddgr = DDGRProvider()
        self.bing = BingProvider()
        self.parser = parser or YTDLPParser()
        self.force_fallback = force_fallback

    def search(self, query: str) -> list[SearchResult]:
        # 用核心剧名搜索：剥离「全集/22集/在线观看」等修饰词。
        # 带空格和修饰词的长短语会让 Bing 返回跑偏的结果（如单字字典条目），
        # 搜核心剧名才能拿到真实的影视/视频页面。
        search_query = core_title(query) or query
        if search_query != query:
            logger.info("搜索查询净化：%r → %r", query, search_query)
        raw_results: list[SearchResult] = []
        if not self.force_fallback:
            try:
                raw_results = self.ddgr.search(search_query)
                logger.info("ddgr 返回 %d 条候选结果", len(raw_results))
            except DDGRUnavailableError as exc:
                logger.warning("ddgr 不可用，切换降级源：%s", exc)

        # 保留全部维度（作品/资源/合集/资讯）：作品条目供元数据与预期集数识别，
        # 视频页面供解析播放。是否降级只看「有没有视频页面候选」。
        results = self.deduplicate(raw_results)
        if not self.filter_playable(results) and settings.fallback_search_enabled:
            try:
                fallback = self.bing.search(search_query)
                logger.info("Bing 返回 %d 条候选结果", len(fallback))
                results = self.deduplicate(results + fallback)
            except Exception:
                logger.exception("Bing 降级搜索失败")

        video_count = len(self.filter_playable(results))
        logger.info("搜索结果：%d 条（其中视频页面 %d 条）", len(results), video_count)
        return self.mixed_sort(results)

    @staticmethod
    def _query_variants(q: str) -> list[str]:
        """跨平台、跨表达方式检索整部剧，而不是只找一条能播放的链接。

        不使用 site: 限定，避免遗漏未预先列入名单的视频站、长尾站点
        和个人上传的播放列表。不同搜索短语用于覆盖单集页、合集页、
        播放列表和季/集目录等不同索引形态。
        """
        variants = [
            q,
            f"{q} 全集",
            f"{q} 全部剧集",
            f"{q} 分集列表",
            f"{q} 播放列表",
            f"{q} 每一集 在线观看",
            f"{q} 完整版 视频",
            f"{q} 第1集",
            f"{q} 第2集",
            f"{q} 第10集",
            f"{q} 第20集",
            f"{q} 第一季 全集",
            f"{q} season episodes",
        ]
        # 保序去重，避免短剧名/查询词本身重复。
        return list(dict.fromkeys(variants))

    def search_playable(self, query: str, max_candidates: int | None = None,
                        progress_cb: Callable[[str], None] | None = None,
                        cancel_event: Event | None = None
                        ) -> PlayableSearchOutcome:
        """只返回真实可播放的源；找不到就换查询变体循环，直到找到或探满上限。

        - 资讯/作品条目不展示、不计数，仅留在 context 供元数据识别。
        - 视频候选先按剧名过滤干扰项，再用 yt-dlp 实际验证可播放性。
        - 每个通用变体都并发查询 ddgr 与 Bing，不限定具体视频平台。
        """
        from core.episodes.episode_service import EpisodeService
        from core.parser.resource_parser import parse_resources_grouped

        cap = max_candidates or settings.search_max_candidates
        search_query = core_title(query) or query
        if search_query != query:
            logger.info("搜索查询净化：%r → %r", query, search_query)
        svc = EpisodeService(search_query)
        outcome = PlayableSearchOutcome()
        seen: set[str] = set()
        variants = self._query_variants(search_query)

        for vi, variant in enumerate(variants, 1):
            if cancel_event and cancel_event.is_set():
                logger.info("搜索任务已取消")
                break
            if outcome.examined >= cap:
                break
            raw: list[SearchResult] = []
            providers = []
            if not self.force_fallback:
                providers.append(("ddgr", self.ddgr))
            if settings.fallback_search_enabled:
                providers.append(("Bing", self.bing))

            # 主源与降级源并发请求，避免等待一个搜索源超时后才启动另一个。
            if providers:
                with ThreadPoolExecutor(max_workers=len(providers)) as executor:
                    futures = {
                        executor.submit(provider.search, variant): name
                        for name, provider in providers
                    }
                    for future in as_completed(futures):
                        name = futures[future]
                        try:
                            found = future.result()
                            raw.extend(found)
                            logger.info("%s「%s」返回 %d 条", name, variant, len(found))
                        except DDGRUnavailableError as exc:
                            logger.warning("ddgr 不可用：%s", exc)
                        except Exception:
                            logger.exception("%s 搜索失败：%s", name, variant)
            if not raw:
                continue

            new: list[SearchResult] = []
            for r in self.deduplicate(raw):
                key = _url_key(r.url)
                if key in seen:
                    continue
                seen.add(key)
                new.append(r)
            if not new:
                continue
            outcome.context.extend(new)
            outcome.pages = vi

            candidates = [
                r for r in new
                if r.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
                and svc.is_relevant(f"{r.title} {r.snippet}")
            ]
            candidates = candidates[: cap - outcome.examined]
            outcome.examined += len(candidates)
            logger.info("变体%d「%s」：新增 %d 条，视频候选 %d 条（累计探测 %d/%d）",
                        vi, variant, len(new), len(candidates), outcome.examined, cap)

            if candidates:
                if cancel_event and cancel_event.is_set():
                    logger.info("搜索任务在资源解析前取消")
                    break
                grouped = parse_resources_grouped([r.url for r in candidates])
                for r in candidates:
                    entries = grouped.get(r.url, [])
                    outcome.parsed.extend(entries)
                    if any(p.playable for p in entries):
                        r.raw["verified_playable"] = True
                        outcome.playable.append(r)
                        logger.info("验证可播放：%s | %s", r.title[:40], r.url[:60])

            if progress_cb:
                progress_cb(
                    f"查询{vi}/{len(variants)}「{variant}」：已探测 {outcome.examined}/{cap} 条，"
                    f"找到 {len(outcome.playable)} 个可播放源"
                )
            if outcome.playable:
                logger.info("第 %d 个查询变体累计找到 %d 个可播放页面，继续检索其他集和平台",
                            vi, len(outcome.playable))

        logger.info("可播放验证搜索结束：%d 个可播放源 / 探测 %d 条候选 / %d 个变体",
                    len(outcome.playable), outcome.examined, outcome.pages)
        outcome.playable = self.mixed_sort(outcome.playable)
        return outcome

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
            key = _url_key(r.url)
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
