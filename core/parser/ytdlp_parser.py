"""yt-dlp 封装：解析具体视频页 → ParsedResource。只有拿到直链才 playable。"""
from __future__ import annotations

import json
import logging
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.config import settings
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
        cmd = self._build_command(url)
        logger.info("yt-dlp 解析：%s", url)
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout,
                encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            return ParsedResource(url=url, error=f"解析超时（{self.timeout}s）")
        except FileNotFoundError:
            return ParsedResource(url=url, error=f"yt-dlp 未安装：{self.ytdlp_path}")

        if proc.returncode != 0:
            lines = (proc.stderr or "").strip().splitlines()
            err = lines[-1][:200] if lines else f"返回码 {proc.returncode}"
            return ParsedResource(url=url, platform=detect_platform(_host(url)), error=err)

        raw = proc.stdout.strip()
        if not raw:
            return ParsedResource(url=url, error="yt-dlp 无输出")
        try:
            info: dict[str, Any] = json.loads(raw)
        except json.JSONDecodeError as exc:
            return ParsedResource(url=url, error=f"JSON 解析失败：{exc}")
        return self._to_resource(info, url, default_season)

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
        formats = []
        for f in info.get("formats") or []:
            if not isinstance(f, dict) or not f.get("url"):
                continue
            formats.append(MediaFormat(
                format_id=str(f.get("format_id", "")), ext=f.get("ext", "") or "",
                resolution=f.get("format_note") or f.get("resolution") or "",
                url=f["url"], protocol=f.get("protocol", "") or "",
                filesize=f.get("filesize") or f.get("filesize_approx"),
            ))
        if not formats and info.get("url"):
            formats.append(MediaFormat(format_id="0", url=info["url"], ext=info.get("ext", "") or ""))

        playable = bool(formats) and info.get("_type") != "playlist"
        return ParsedResource(
            url=url, title=title, platform=detect_platform(_host(info.get("webpage_url") or url)),
            duration=int(info.get("duration") or 0),
            description=(info.get("description") or "")[:500],
            thumbnail=info.get("thumbnail") or "", uploader=info.get("uploader") or "",
            season=hint.season, episode=hint.episode, formats=formats, playable=playable,
            raw={"id": info.get("id"), "webpage_url": info.get("webpage_url")},
        )
