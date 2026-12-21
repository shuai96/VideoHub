"""资源解析编排：单页直接解析；合集/播放列表自动展开为分集。

这是详情/CLI 解析的统一入口。修复点：此前直接用 YTDLPParser.parse_many，
合集页被当成「单条无集数资源」（episode=None）而在整合阶段被丢弃，
导致剧集列表恒为空。这里对 _type=playlist 的结果调用 PlaylistParser 展开。
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.config import settings
from core.models import ParsedResource
from core.parser.playlist_parser import PlaylistParser
from core.parser.ytdlp_parser import YTDLPParser

logger = logging.getLogger(__name__)


def parse_resources(urls: list[str], default_season: int | None = None,
                    max_workers: int | None = None) -> list[ParsedResource]:
    """解析一批页面 URL，合集自动展开为分集资源。"""
    grouped = parse_resources_grouped(urls, default_season, max_workers)
    out: list[ParsedResource] = []
    for entries in grouped.values():
        out.extend(entries)
    return out


def parse_resources_grouped(urls: list[str], default_season: int | None = None,
                            max_workers: int | None = None
                            ) -> dict[str, list[ParsedResource]]:
    """按源页 URL 分组返回解析结果：{输入URL: [该页解析/展开出的资源]}。

    供搜索阶段逐候选判定「是否真实可播放」。
    """
    if not urls:
        return {}
    parser = YTDLPParser()
    playlist = PlaylistParser()
    workers = max_workers or settings.max_parse_workers

    # 1) 并行解析每个页面（单页拿到元数据/直链，合集拿到 _type=playlist）。
    singles: list[ParsedResource] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(parser.parse, u, default_season): u for u in urls}
        for fut in as_completed(futures):
            u = futures[fut]
            try:
                singles.append(fut.result())
            except Exception as exc:
                logger.warning("页面解析异常 %s：%s", u, exc)
                singles.append(ParsedResource(url=u, error=str(exc)))

    # 2) 并行展开合集页。
    playlist_urls = [r.url for r in singles if r.raw.get("is_playlist")]
    expanded: dict[str, list[ParsedResource]] = {}
    if playlist_urls:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futures = {ex.submit(playlist.parse_playlist, u, default_season): u
                       for u in playlist_urls}
            for fut in as_completed(futures):
                u = futures[fut]
                try:
                    expanded[u] = fut.result()
                except Exception as exc:
                    logger.warning("合集展开失败 %s：%s", u, exc)
                    expanded[u] = []

    # 3) 汇总：合集用展开后的分集替换；展开失败则保留原资源作为整体入口。
    grouped: dict[str, list[ParsedResource]] = {}
    for res in singles:
        if res.raw.get("is_playlist"):
            entries = expanded.get(res.url) or []
            if entries:
                grouped[res.url] = entries
                continue
            logger.info("合集未能展开为分集，保留整体资源：%s", res.url)
        grouped[res.url] = [res]
    logger.info("资源解析完成：%d 个页面 → %d 条分集资源",
                len(urls), sum(len(v) for v in grouped.values()))
    return grouped