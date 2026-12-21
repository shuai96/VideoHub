"""播放列表/合集解析：flat-playlist 拿到分集线索（playable=False，需二次解析）。"""
from __future__ import annotations

import json
import logging
import subprocess
from typing import Any

from app.config import settings
from core.models import ParsedResource
from core.parser.episode_extractor import extract
from core.search.ddgr_provider import detect_platform

logger = logging.getLogger(__name__)


def _host(url: str) -> str:
    from urllib.parse import urlparse
    return (urlparse(url).hostname or "").lower()


class PlaylistParser:
    def __init__(self, ytdlp_path: str | None = None, timeout: int | None = None) -> None:
        self.ytdlp_path = ytdlp_path or settings.ytdlp_path
        self.timeout = timeout or settings.parse_timeout

    def parse_playlist(self, url: str, default_season: int | None = None) -> list[ParsedResource]:
        cmd = [self.ytdlp_path, "--dump-json", "--flat-playlist",
               "--no-warnings", "--no-update", url]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout,
                encoding="utf-8", errors="replace",
            )
        except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
            logger.warning("合集解析失败：%s", exc)
            return []
        if proc.returncode != 0:
            logger.warning("合集解析返回码 %d", proc.returncode)
            return []

        entries = []
        for line in proc.stdout.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                info: dict[str, Any] = json.loads(line)
            except json.JSONDecodeError:
                continue
            if info.get("_type") == "playlist":
                continue
            title = info.get("title") or ""
            entry_url = info.get("webpage_url") or info.get("url") or ""
            hint = extract(title, default_season)
            entries.append(ParsedResource(
                url=entry_url, title=title,
                platform=detect_platform(_host(entry_url or url)),
                duration=int(info.get("duration") or 0),
                season=hint.season, episode=hint.episode,
                playable=False, raw={"id": info.get("id")},
            ))
        return entries
