"""yt-dlp 封装：解析视频页面元数据与媒体格式。"""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.config import settings
from core.command import run_command
from core.models import MediaFormat, ParsedResource
from core.parser.episode_extractor import extract
from core.search.ddgr_provider import detect_platform

logger = logging.getLogger(__name__)


def _host(url: str) -> str:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "").lower()


class YTDLPParser:
    def __init__(self, ytdlp_path: str | None = None, timeout: int | None = None,
                 max_workers: int | None = None) -> None:
        self.ytdlp_path = ytdlp_path or settings.ytdlp_path
        self.timeout = timeout or settings.parse_timeout
        self.max_workers = max_workers or settings.max_parse_workers

    def _build_command(self, url: str) -> list[str]:
        return [
            self.ytdlp_path, "--dump-single-json", "--no-warnings",
            "--no-update", "--skip-download", "--socket-timeout", "10", url,
        ]

    def parse(self, url: str, default_season: int | None = None) -> ParsedResource:
        # 并发解析时站点可能限流（如 CCTV 间歇性 No video formats found），
        # 单独请求却成功。失败自动退避重试，避免把真实可播放源误判为不可播放。
        resource = ParsedResource(url=url, error="未解析")
        for attempt in range(3):
            resource = self._parse_once(url, default_season)
            if resource.playable or resource.raw.get("is_playlist"):
                return resource
            if attempt < 2:
                delay = 2.0 * (attempt + 1)
                logger.info("解析未获直链（%s），%.0fs 后重试 %d/3：%s",
                            (resource.error or "无格式")[:60], delay, attempt + 2, url[:60])
                time.sleep(delay)
        return resource

    def _parse_once(self, url: str, default_season: int | None = None) -> ParsedResource:
        cmd = self._build_command(url)
        result = run_command(cmd, timeout=self.timeout, label="yt-dlp")
        if result.error:
            return ParsedResource(url=url, platform=detect_platform(_host(url)),
                                  error=result.error)
        if result.returncode != 0:
            lines = (result.stderr or "").strip().splitlines()
            err = "\n".join(lines[-4:])[:600] if lines else f"返回码 {result.returncode}"
            return ParsedResource(url=url, platform=detect_platform(_host(url)), error=err)

        raw = result.stdout.strip()
        if not raw:
            return ParsedResource(url=url, error="yt-dlp 无输出")
        try:
            info: dict[str, Any] = json.loads(raw)
        except json.JSONDecodeError as exc:
            return ParsedResource(url=url, error=f"JSON 解析失败：{exc}")
        resource = self._to_resource(info, url, default_season)
        logger.info("yt-dlp 结果：%s | S%sE%s | 时长%ds | 格式%d个 | playable=%s",
                    resource.title[:40], resource.season, resource.episode,
                    resource.duration, len(resource.formats), resource.playable)
        return resource

    def parse_many(self, urls: list[str], default_season: int | None = None) -> list[ParsedResource]:
        out = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            futures = {ex.submit(self.parse, u, default_season): u for u in urls}
            for fut in as_completed(futures):
                try:
                    out.append(fut.result())
                except Exception as exc:
                    out.append(ParsedResource(url=futures[fut], error=str(exc)))
        return out

    def _to_resource(self, info: dict[str, Any], url: str, default_season: int | None) -> ParsedResource:
        title = info.get("title") or ""
        hint = extract(title, default_season)
        formats: list[MediaFormat] = []
        format_items = info.get("formats") or []
        if not format_items and isinstance(info.get("requested_formats"), list):
            format_items = info["requested_formats"]
        for f in format_items:
            if not isinstance(f, dict) or not f.get("url"):
                continue
            formats.append(MediaFormat(
                format_id=str(f.get("format_id", "")), ext=f.get("ext", "") or "",
                resolution=f.get("format_note") or f.get("resolution") or "",
                url=f["url"], protocol=f.get("protocol", "") or "",
                filesize=f.get("filesize") or f.get("filesize_approx"),
            ))
        if not formats and info.get("url"):
            formats.append(MediaFormat(
                format_id="0", url=info["url"], ext=info.get("ext", "") or "",
                protocol=info.get("protocol", "") or "",
            ))

        is_playlist = info.get("_type") in ("playlist", "multi_video")
        # playable 表示该页面可交给 MPV/yt-dlp 尝试，不再等同于“已拿到单条直链”。
        page_url = info.get("webpage_url") or url
        playable = not is_playlist and bool(formats or page_url)
        return ParsedResource(
            url=url, title=title, platform=detect_platform(_host(page_url)),
            duration=int(info.get("duration") or 0),
            description=(info.get("description") or "")[:500],
            thumbnail=info.get("thumbnail") or "", uploader=info.get("uploader") or "",
            season=hint.season, episode=hint.episode, formats=formats, playable=playable,
            raw={"id": info.get("id"), "webpage_url": info.get("webpage_url"),
                 "extractor": info.get("extractor"), "is_playlist": is_playlist},
        )
