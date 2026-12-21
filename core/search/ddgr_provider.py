"""ddgr 搜索提供者（主力源）。

命令必须带 --noua（用户要求）：禁用自动更新 User-Agent，避免卡在 UA 更新请求。
"""
from __future__ import annotations

import json
import logging
import shlex
import subprocess
from typing import Any

from app.config import settings
from core.models import Platform, ResultCategory, SearchResult

logger = logging.getLogger(__name__)


class DDGRUnavailableError(RuntimeError):
    pass


def detect_platform(host: str) -> Platform:
    mapping = {
        "bilibili.com": Platform.BILIBILI, "b23.tv": Platform.BILIBILI,
        "youtube.com": Platform.YOUTUBE, "youtu.be": Platform.YOUTUBE,
        "v.qq.com": Platform.TENCENT, "iqiyi.com": Platform.IQIYI,
        "youku.com": Platform.YOUKU, "mgtv.com": Platform.MGTV,
        "sogou.com": Platform.SOGOU, "baidu.com": Platform.BAIDU,
    }
    for domain, platform in mapping.items():
        if domain in host:
            return platform
    return Platform.OTHER


def classify_result(title: str, url: str, snippet: str = "") -> tuple[ResultCategory, Platform]:
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    platform = detect_platform(host)
    text = f"{title} {snippet}"

    if any(d in host for d in ("themoviedb.org", "tvmao.com", "baike.baidu.com")):
        return ResultCategory.WORK, platform
    if "douban.com" in host and "/subject/" in url and "/discussion/" not in url:
        return ResultCategory.WORK, platform

    video_platform = platform in (
        Platform.BILIBILI, Platform.TENCENT, Platform.IQIYI,
        Platform.YOUTUBE, Platform.YOUKU, Platform.MGTV,
    )
    collection_words = ("全22集", "全集", "完整第一季", "完整版", "合集", "共22集", "全24集")
    if video_platform and any(w in text for w in collection_words):
        return ResultCategory.COLLECTION, platform
    if video_platform:
        return ResultCategory.RESOURCE, platform
    return ResultCategory.INFO, platform


class DDGRProvider:
    def __init__(self, ddgr_path: str | None = None, timeout: int | None = None,
                 max_results: int | None = None, extra_args: str | None = None) -> None:
        self.ddgr_path = ddgr_path or settings.ddgr_path
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results
        self.extra_args = extra_args if extra_args is not None else settings.ddgr_extra_args

    def _build_command(self, query: str) -> list[str]:
        cmd = [self.ddgr_path, "--json", "--noua"]
        for arg in shlex.split(self.extra_args):
            if arg not in cmd:
                cmd.append(arg)
        cmd += ["-n", str(self.max_results), query]
        return cmd

    def search(self, query: str) -> list[SearchResult]:
        cmd = self._build_command(query)
        logger.info("ddgr 搜索：%s", " ".join(shlex.quote(c) for c in cmd))
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout,
                encoding="utf-8", errors="replace",
            )
        except FileNotFoundError as exc:
            raise DDGRUnavailableError(f"ddgr 未安装：{self.ddgr_path}") from exc
        except subprocess.TimeoutExpired as exc:
            raise DDGRUnavailableError(f"ddgr 超时（{self.timeout}s）") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:300]
            raise DDGRUnavailableError(f"ddgr 返回码 {proc.returncode}：{detail}")
        return self._parse_output(proc.stdout)

    def _parse_output(self, raw: str) -> list[SearchResult]:
        raw = raw.strip()
        start = raw.find("[")
        if start == -1:
            raise DDGRUnavailableError(f"ddgr 输出无 JSON：{raw[:200]}")
        try:
            data: list[dict[str, Any]] = json.loads(raw[start:])
        except json.JSONDecodeError as exc:
            raise DDGRUnavailableError(f"ddgr JSON 解析失败：{exc}") from exc

        results = []
        for item in data:
            url, title = item.get("url", ""), item.get("title", "")
            if not url or not title:
                continue
            snippet = item.get("abstract", "")
            category, platform = classify_result(title, url, snippet)
            results.append(SearchResult(
                title=title, url=url, snippet=snippet, source="ddgr",
                category=category, platform=platform, raw=item,
            ))
        return results
