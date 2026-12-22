"""资源解析编排：单页直接解析；合集/播放列表自动展开为分集。

这是详情/CLI 解析的统一入口。修复点：此前直接用 YTDLPParser.parse_many，
合集页被当成「单条无集数资源」（episode=None）而在整合阶段被丢弃，
导致剧集列表恒为空。这里对 _type=playlist 的结果调用 PlaylistParser 展开。
"""
from __future__ import annotations

import logging
from typing import Callable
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
                            max_workers: int | None = None,
                            progress_cb: Callable[[int, int], None] | None = None,
                            result_cb: Callable[[str, list[ParsedResource]], None] | None = None
                            ) -> dict[str, list[ParsedResource]]:
    """按源页 URL 分组返回解析结果：{输入URL: [该页解析/展开出的资源]}。

    供搜索阶段逐候选判定「是否真实可播放」。
    """
    if not urls:
        return {}
    parser = YTDLPParser()
    playlist = PlaylistParser()
    workers = max_workers or settings.max_parse_workers

    # 每个页面独立完成解析（合集则先展开），完成一个就回调一次。
    # UI 因此可以准确展示验证进度，并且只收到已经完成验证的资源。
    grouped: dict[str, list[ParsedResource]] = {}
    completed = 0

    def parse_one(url: str) -> tuple[str, list[ParsedResource]]:
        try:
            parsed = parser.parse(url, default_season)
            if parsed.raw.get("is_playlist"):
                entries = playlist.parse_playlist(url, default_season)
                if entries:
                    return url, entries
            return url, [parsed]
        except Exception as exc:
            logger.warning("页面解析异常 %s：%s", url, exc)
            return url, [ParsedResource(url=url, error=str(exc))]

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(parse_one, url): url for url in urls}
        for fut in as_completed(futures):
            url = futures[fut]
            try:
                parsed_url, entries = fut.result()
            except Exception as exc:
                logger.warning("页面解析任务异常 %s：%s", url, exc)
                parsed_url, entries = url, [ParsedResource(url=url, error=str(exc))]
            grouped[parsed_url] = entries
            completed += 1
            if result_cb:
                result_cb(parsed_url, entries)
            if progress_cb:
                progress_cb(completed, len(urls))

    logger.info("资源解析完成：%d 个页面 → %d 条分集资源",
                len(urls), sum(len(v) for v in grouped.values()))
    return grouped