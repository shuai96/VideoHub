"""整合搜索线索与已解析资源，生成作品/剧集模型并计算单季完整度。

红线：
- 预期集数只来自作品元数据，不用搜索网页数量推测。
- playable 只来自 yt-dlp 实际解析出的直链。
- 按剧名过滤干扰项（如"夜行法医"混入"不死法医"）。
"""
from __future__ import annotations

import logging
import re
from collections import defaultdict

from core.models import (
    CompletenessReport, Episode, ParsedResource, ResultCategory, SearchResult, Work,
)
from core.parser.episode_extractor import core_title, extract

logger = logging.getLogger(__name__)


class EpisodeService:
    """按作品标题与可选别名筛选资源，并汇总元数据和分集线路。"""

    def __init__(self, title: str, aliases: list[str] | None = None) -> None:
        # 用核心剧名（剥离「全集/22集/在线观看」等搜索修饰词）做匹配与显示，
        # 否则整条查询作为剧名会让所有搜索结果都被判为不相关。
        self.title = core_title(title)
        self.aliases = aliases or []

    def is_relevant(self, text: str) -> bool:
        """忽略空白和标点后做包含匹配；不在此处推断标题的语义等价关系。"""
        norm = _normalize(text)
        return any(_normalize(name) and _normalize(name) in norm
                   for name in [self.title] + self.aliases)

    def infer_expected_episodes(self, works: list[SearchResult]) -> int | None:
        """仅从相关作品类结果的明确季集提示中取得预期集数。"""
        for r in works:
            if r.category != ResultCategory.WORK or not self.is_relevant(r.title):
                continue
            hint = extract(f"{r.title} {r.snippet}")
            if hint.total_episodes:
                return hint.total_episodes
        return None

    def infer_metadata(self, works: list[SearchResult]) -> dict:
        """从相关作品结果的标题与摘要补充可直接识别的年份、简介、地区。"""
        meta: dict = {}
        for r in works:
            if r.category != ResultCategory.WORK or not self.is_relevant(r.title):
                continue
            text = f"{r.title} {r.snippet}"
            if meta.get("year") is None and (ym := re.search(r"(19|20)\d{2}", text)):
                meta["year"] = int(ym.group(0))
            if meta.get("synopsis") is None and len(r.snippet) > 30:
                meta["synopsis"] = r.snippet
            if meta.get("region") is None:
                for region in ("美国", "英国", "日本", "韩国", "中国"):
                    if region in text:
                        meta["region"] = region
                        break
        return meta

    def build_work(self, search_results: list[SearchResult],
                   parsed_resources: list[ParsedResource]) -> Work:
        """先按作品筛选，再把可播放且集号已知的资源聚合到 Work。

        播放列表展开条目的标题可能不含作品名，因此这类条目使用其来源已筛选
        的前提；普通页面仍按标题再次过滤，以减少同名作品带来的误归类。
        """
        relevant = [r for r in search_results if self.is_relevant(f"{r.title} {r.snippet}")]
        works_meta = [r for r in relevant if r.category == ResultCategory.WORK]
        meta = self.infer_metadata(works_meta)

        work = Work(
            title=self.title, year=meta.get("year"), region=meta.get("region", ""),
            synopsis=meta.get("synopsis", ""),
            expected_episodes=self.infer_expected_episodes(works_meta),
        )

        by_key: dict[tuple[int, int], list[ParsedResource]] = defaultdict(list)
        for res in parsed_resources:
            # 只有 yt-dlp 已确认可播放的资源才能进入作品详情和线路列表。
            if not res.playable or res.episode is None:
                continue
            # 合集展开的资源来自已通过剧名筛选的目标页，标题可能不含剧名，
            # 不再二次按标题过滤；普通资源仍过滤干扰项（如"夜行法医"）。
            if not res.raw.get("from_playlist") and not self.is_relevant(res.title):
                continue
            if res.season is None:
                logger.debug("资源季号未识别，按第 1 季归并：%s", res.title[:60])
            by_key[(res.season or 1, res.episode)].append(res)

        for (season, number), resources in by_key.items():
            ep = Episode(season=season, number=number, title=_pick_title(resources))
            for r in resources:
                ep.add_resource(r)
            work.add_episode(ep)
        # 季数只反映真实解析结果，没有剧集时保持 None（不假定为 1）。
        work.seasons = len(work.season_numbers()) or None
        logger.info("整合完成：%s | 剧集 %d 集 | 季 %s | 预期集数 %s",
                    work.title, len(work.episodes), work.season_numbers() or "无",
                    work.expected_episodes)
        return work

    def completeness(self, work: Work, season: int | None = None) -> CompletenessReport:
        """统计指定季的已发现/可播放剧集；缺集仅以作品元数据的预期数为准。"""
        if season is None:
            season = work.first_season if work.first_season is not None else 1
        eps = [e for e in work.episodes.values() if e.season == season]
        found = len(eps)
        playable = sum(1 for e in eps if e.is_playable)
        expected = work.expected_episodes
        missing_numbers: list[int] = []
        if expected:
            present = {e.number for e in eps}
            missing_numbers = [n for n in range(1, expected + 1) if n not in present]
        return CompletenessReport(
            expected=expected, found=found, missing=len(missing_numbers),
            playable=playable, missing_numbers=missing_numbers, season=season,
        )


def _pick_title(resources: list[ParsedResource]) -> str:
    titles = [r.title for r in resources if r.title]
    return max(titles, key=len) if titles else ""


def _normalize(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text, flags=re.UNICODE).lower()
