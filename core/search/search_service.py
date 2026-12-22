"""搜索服务：ddgr、Bing、Google 与可选百度并发检索，去重与混合排序。

search_playable：只展示真实可播放的源。逐页搜索 → yt-dlp 验证 →
无可播放源则翻页继续，直到找到或探测满上限（默认 300 条视频候选，
资讯/作品不计数、不展示）。
"""
from __future__ import annotations

import logging
import asyncio
from dataclasses import dataclass, field
from threading import Event
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlparse

from app.config import settings
from core.models import ParsedResource, ResultCategory, SearchResult
from core.parser.episode_extractor import core_title
from core.parser.ytdlp_parser import YTDLPParser
from core.search.bing_provider import BingProvider
from core.search.baidu_provider import BaiduProvider
from core.search.google_provider import GoogleProvider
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
    tracking = {"spm", "spm_id_from", "from", "share_source", "share_medium", "vd_source", "feature"}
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
        """创建各搜索 Provider 与页面解析器；允许注入解析器便于复用配置。"""
        self.ddgr = DDGRProvider()
        self.bing = BingProvider()
        self.baidu = BaiduProvider()
        self.google = GoogleProvider()
        self.parser = parser or YTDLPParser()
        self.force_fallback = force_fallback

    def search(self, query: str) -> list[SearchResult]:
        """运行常规搜索并合并各来源结果；单 Provider 失败不会阻断其他来源。"""
        # 用核心剧名搜索：剥离「全集/22集/在线观看」等修饰词。
        # 带空格和修饰词的长短语会让 Bing 返回跑偏的结果（如单字字典条目），
        # 搜核心剧名才能拿到真实的影视/视频页面。
        search_query = core_title(query) or query
        if search_query != query:
            logger.info("搜索查询净化：%r → %r", query, search_query)
        raw_results: list[SearchResult] = []
        if not self.force_fallback and settings.ddgr_enabled:
            try:
                raw_results = self.ddgr.search(search_query)
                logger.info("ddgr 返回 %d 条候选结果", len(raw_results))
            except DDGRUnavailableError as exc:
                logger.warning("ddgr 不可用，继续使用其他搜索源：%s", exc)

        # 各 Provider 独立失败；某个源超时不应阻止其他来源返回结果。
        results = self.deduplicate(raw_results)
        fallback_results: list[SearchResult] = []
        if settings.fallback_search_enabled and settings.bing_enabled:
            try:
                fallback_results = self.bing.search(search_query)
            except Exception:
                logger.exception("Bing 搜索失败")
        google_results: list[SearchResult] = []
        if settings.google_enabled:
            try:
                google_results = self.google.search(search_query)
            except Exception:
                logger.exception("Google 搜索失败")
        if settings.baidu_enabled and self.baidu.is_configured:
            try:
                fallback_results.extend(self.baidu.search(search_query))
            except Exception:
                logger.exception("百度千帆搜索失败")
        logger.info("其他搜索源返回：Bing/百度 %d 条，Google %d 条",
                    len(fallback_results), len(google_results))
        results = self.deduplicate(results + fallback_results + google_results)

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
                        cancel_event: Event | None = None,
                        results_cb: Callable[[list[SearchResult]], None] | None = None,
                        validation_progress_cb: Callable[[int, int, int], None] | None = None
                        ) -> PlayableSearchOutcome:
        """只返回真实可播放的源；多搜索源并发检索，逐页验证后推送。

        - 资讯/作品条目不展示、不计数，仅留在 context 供元数据识别。
        - 视频候选先按剧名过滤干扰项，再用 yt-dlp 实际验证可播放性。
        - 仅在单页验证成功后推送到 UI；验证进度按完成页面数实时回报。
        - 每个通用变体都并发查询 ddgr 与 Bing，不限定具体视频平台。

        搜索并发与解析并发分属两个阶段：前者限流 Provider 请求，后者由资源
        解析编排控制。取消标志在扇出及验证前检查；已完成的单页回调仍可更新
        outcome，context 始终保留候选线索以便上层识别作品元数据。
        """
        from core.episodes.episode_service import EpisodeService
        from core.parser.resource_parser import parse_resources_grouped

        cap = max_candidates or settings.search_max_candidates
        from core.search.query_planner import QueryPlanner

        # 规则模式始终可用；可选 LLM 只扩展检索词，不决定资源是否可播放。
        plan = QueryPlanner().plan(query)
        search_query = plan.normalized_title or core_title(query) or query
        logger.info("查询计划：title=%r variants=%d prompt=%s",
                    search_query, len(plan.variants), plan.prompt_version)
        svc = EpisodeService(search_query)
        outcome = PlayableSearchOutcome()
        # 默认规则模式保留经过既有测试的高召回查询模板；LLM 启用时使用模型生成的结构化变体。
        variants = ([item.query for item in plan.variants]
                    if settings.query_llm_enabled and plan.variants
                    else self._query_variants(search_query))

        # 对所有通用查询变体做有限并发扇出，避免逐个等待搜索源超时。
        # 不对视频站点写死 site: 过滤；每个变体同时询问 ddgr 与 Bing。
        providers = []
        if not self.force_fallback and settings.ddgr_enabled:
            providers.append(("ddgr", self.ddgr))
        if settings.fallback_search_enabled and settings.bing_enabled:
            providers.append(("Bing", self.bing))
        if settings.google_enabled:
            providers.append(("Google", self.google))
        if settings.baidu_enabled and self.baidu.is_configured:
            providers.append(("百度", self.baidu))

        tasks = [
            (variant, name, provider)
            for variant in variants
            for name, provider in providers
        ]
        # 每轮搜索重置 Google 熔断状态；一旦收到过渡页/限制页，
        # 后续排队中的 Google 变体直接跳过，避免重复请求同一异常页面。
        if settings.google_enabled and hasattr(self.google, "begin_search_batch"):
            self.google.begin_search_batch()
        raw: list[SearchResult] = []
        if tasks:
            async def collect_provider_results() -> None:
                """TaskGroup 并发扇出；单个 Provider 失败不会取消其他请求。"""
                semaphore = asyncio.Semaphore(8)
                completed = 0

                async def run_one(variant: str, name: str, provider) -> None:
                    """执行一个 provider/query 组合，并在 finally 中上报完成进度。"""
                    nonlocal completed
                    if cancel_event and cancel_event.is_set():
                        return
                    async with semaphore:
                        if not getattr(provider, "is_available", True):
                            logger.info("%s 本轮不可用，跳过查询：%s", name, variant)
                            completed += 1
                            if progress_cb:
                                progress_cb(
                                    f"全网检索中：已完成 {completed}/{len(tasks)} 个搜索请求，"
                                    f"累计收集 {len(raw)} 条线索"
                                )
                            return
                        try:
                            found = await asyncio.to_thread(provider.search, variant)
                            raw.extend(found)
                            logger.info("%s「%s」返回 %d 条", name, variant, len(found))
                        except DDGRUnavailableError as exc:
                            logger.warning("ddgr 不可用：%s", exc)
                        except Exception:
                            logger.exception("%s 搜索失败：%s", name, variant)
                        finally:
                            completed += 1
                            if progress_cb:
                                progress_cb(
                                    f"全网检索中：已完成 {completed}/{len(tasks)} 个搜索请求，"
                                    f"累计收集 {len(raw)} 条线索"
                                )

                async with asyncio.TaskGroup() as group:
                    for variant, name, provider in tasks:
                        group.create_task(run_one(variant, name, provider))

            asyncio.run(collect_provider_results())
        if not (cancel_event and cancel_event.is_set()):
            unique_results = self.deduplicate(raw)

            # 可选静态爬虫只采集搜索 Provider 已发现的公开页面，不主动扩散。
            if settings.crawler_enabled and unique_results:
                try:
                    from core.crawler.http_crawler import HTTPCrawler

                    crawl_targets = [
                        item.url for item in unique_results
                        if item.url.startswith(("http://", "https://"))
                    ][:settings.crawler_max_pages]
                    crawler = HTTPCrawler(
                        concurrency=4, per_host=1,
                        timeout=settings.crawler_timeout,
                        max_pages=settings.crawler_max_pages,
                    )
                    pages = asyncio.run(crawler.crawl_many(crawl_targets))
                    # 静态采集未拿到有效标题/描述时，再按需启动 Playwright；
                    # Playwright 是可选依赖，缺失或浏览器不可用时不影响搜索主流程。
                    dynamic_targets = [
                        page.url for page in pages
                        if not page.error and page.status_code == 200
                        and (not page.title and not page.description)
                    ][:settings.crawler_max_pages]
                    if dynamic_targets:
                        # 只将静态抓取成功但缺少标题/简介的页面送入动态浏览器。
                        try:
                            from core.crawler.playwright_crawler import PlaywrightCrawler
                            dynamic_pages = asyncio.run(PlaywrightCrawler(
                                timeout=settings.crawler_timeout,
                                max_pages=settings.crawler_max_pages,
                                concurrency=2,
                            ).crawl_many(dynamic_targets))
                            dynamic_by_url = {page.url: page for page in dynamic_pages}
                            pages = [
                                dynamic_by_url.get(page.url, page)
                                if (not page.error and page.status_code == 200
                                    and (not page.title and not page.description))
                                and not dynamic_by_url.get(page.url, page).error
                                else page
                                for page in pages
                            ]
                            logger.info("Playwright 动态采集完成：%d/%d",
                                        sum(not page.error for page in dynamic_pages),
                                        len(dynamic_pages))
                        except Exception as exc:
                            logger.warning("Playwright 不可用，保留静态采集结果：%s", exc)
                    metadata_by_url = {page.url: page for page in pages}
                    for item in unique_results:
                        page = metadata_by_url.get(item.url)
                        if page and not page.error:
                            if page.title and len(page.title) > len(item.title):
                                item.raw["provider_title"] = item.title
                                item.title = page.title
                            if page.description and len(page.description) > len(item.snippet):
                                item.snippet = page.description
                            item.raw["crawler"] = {
                                "status": page.status_code,
                                "canonical_url": page.canonical_url,
                                "image": page.image,
                            }
                    logger.info("公开页面采集完成：%d/%d",
                                sum(not page.error for page in pages), len(pages))
                except Exception:
                    logger.exception("公开页面采集失败，继续使用搜索 Provider 结果")

            outcome.context.extend(unique_results)
            outcome.pages = len(variants)
            candidates = [
                result for result in unique_results
                if result.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
                and svc.is_relevant(f"{result.title} {result.snippet}")
            ]
            candidates = candidates[:cap]
            outcome.examined = len(candidates)
            logger.info("全网检索收集 %d 条线索，剧集相关视频页 %d 条（候选上限 %d）",
                        len(unique_results), len(candidates), cap)

            if candidates and not (cancel_event and cancel_event.is_set()):
                by_url = {result.url: result for result in candidates}

                def on_page_verified(url: str, entries: list[ParsedResource]) -> None:
                    """保存已解析资源；只有该页面含 playable 条目才实时推送搜索项。"""
                    result = by_url.get(url)
                    outcome.parsed.extend(entries)
                    if result is not None and any(item.playable for item in entries):
                        result.raw["verified_playable"] = True
                        outcome.playable.append(result)
                        if results_cb:
                            results_cb(self.mixed_sort(list(outcome.playable)))

                def on_validation_progress(done: int, total: int) -> None:
                    """将逐页验证进度连同当前可播放数量转交 UI。"""
                    if validation_progress_cb:
                        validation_progress_cb(done, total, len(outcome.playable))

                grouped = parse_resources_grouped(
                    [result.url for result in candidates],
                    progress_cb=on_validation_progress,
                    result_cb=on_page_verified,
                )
                logger.info("资源解析完成：%d 个页面中 %d 个可播放",
                            len(grouped), len(outcome.playable))

        if progress_cb:
            progress_cb(
                f"全网检索完成：{len(outcome.context)} 条线索，"
                f"解析 {outcome.examined} 个剧集相关页面，"
                f"找到 {len(outcome.playable)} 个可播放入口"
            )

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
        """按保留剧集查询参数的 URL 键去重，冲突时留下摘要更长的记录。"""
        from urllib.parse import urlparse

        seen: dict[str, SearchResult] = {}
        for r in results:
            key = _url_key(r.url)
            if key not in seen or len(r.snippet) > len(seen[key].snippet):
                seen[key] = r
        return list(seen.values())

    @staticmethod
    def mixed_sort(results: list[SearchResult]) -> list[SearchResult]:
        """按合集/资源/作品/资讯，再按平台优先级及标题稳定排序。"""
        def rank(r: SearchResult):
            try:
                p = _PLATFORM_ORDER.index(r.platform.value)
            except ValueError:
                p = len(_PLATFORM_ORDER)
            return (_CATEGORY_WEIGHT.get(r.category, 9), p, r.title)
        return sorted(results, key=rank)
