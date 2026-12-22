"""播放列表/合集解析：展开为分集资源。

B站等站点合集的 flat-playlist 条目往往标题为空、无集数字段，
但 URL 携带 ?p=N（分 P 序号）。这里同时从标题与 URL 提取集数，
并为具体视频页生成含剧名的标题，供整合阶段按 (季, 集) 归并。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.config import settings
from core.command import run_command
from core.models import ParsedResource
from core.parser.episode_extractor import episode_from_url, extract
from core.search.ddgr_provider import detect_platform

logger = logging.getLogger(__name__)


def _host(url: str) -> str:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "").lower()


class PlaylistParser:
    """通过 yt-dlp 展开合集条目，并把可识别的条目映射为分集资源。"""

    def __init__(self, ytdlp_path: str | None = None, timeout: int | None = None) -> None:
        """采用显式配置覆盖应用默认的 yt-dlp 路径和解析超时。"""
        self.ytdlp_path = ytdlp_path or settings.ytdlp_path
        self.timeout = timeout or settings.parse_timeout

    def parse_playlist(self, url: str, default_season: int | None = None) -> list[ParsedResource]:
        """解析一个播放列表页面；不递归进入嵌套合集，也跳过无法确认集号的条目。

        yt-dlp 退出错误、空输出或 JSON 格式错误均返回空列表，让调用方可沿用
        对原始页面的普通解析结果，而不会把错误条目伪装成展开成功。
        """
        cmd = [self.ytdlp_path, "--dump-single-json", "--flat-playlist",
               "--no-warnings", "--no-update", "--socket-timeout", "10", url]
        result = run_command(cmd, timeout=self.timeout, label="yt-dlp-playlist")
        if result.error:
            logger.warning("合集解析失败：%s", result.error)
            return []
        if result.returncode != 0:
            logger.warning("合集解析返回码 %s：%s", result.returncode,
                           (result.stderr or "").strip()[:200])
            return []

        raw = result.stdout.strip()
        if not raw:
            return []
        try:
            info: dict[str, Any] = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning("合集 JSON 解析失败：%s", exc)
            return []

        # 兼容两种输出：单 JSON（含 entries）或逐行 JSON。
        if isinstance(info.get("entries"), list):
            # yt-dlp 的完整播放列表对象带 entries；兼容输出单条对象的情形。
            playlist_title = info.get("title") or ""
            entries_raw = info["entries"]
            total = info.get("playlist_count") or len(entries_raw)
        else:
            playlist_title = ""
            entries_raw = [info]
            total = 1

        entries: list[ParsedResource] = []
        for item in entries_raw:
            if not isinstance(item, dict):
                continue
            if item.get("_type") in ("playlist", "multi_video"):
                continue  # 嵌套合集 V1 不递归
            entry_url = item.get("webpage_url") or item.get("url") or ""
            if not entry_url:
                continue
            title = item.get("title") or ""
            hint = extract(title, default_season)
            episode = hint.episode
            if episode is None:
                # 某些 flat-playlist 条目没有标题集数，但其 URL 查询参数带分 P 编号。
                episode = episode_from_url(entry_url)
            if episode is None:
                logger.debug("合集条目无法确定集数，跳过：%s", entry_url[:80])
                continue
            season = hint.season if hint.season is not None else default_season
            display_title = title or (
                f"{playlist_title} 第{episode:02d}集" if playlist_title else f"第{episode:02d}集"
            )
            entries.append(ParsedResource(
                url=entry_url, title=display_title,
                platform=detect_platform(_host(entry_url or url)),
                duration=int(item.get("duration") or 0),
                season=season, episode=episode,
                # 具体视频页可交给 MPV/yt-dlp 播放（与单页解析语义一致）。
                playable=True,
                raw={"id": item.get("id"), "from_playlist": True,
                     "playlist_title": playlist_title, "playlist_url": url},
            ))
        logger.info("合集展开：%s | 共 %s 条目 → 识别 %d 集（耗时 %.2fs）",
                    url, total, len(entries), result.elapsed)
        return entries