"""Google 网页搜索 Provider（无 API Key，best-effort HTML 解析）。"""
from __future__ import annotations

import logging
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlparse

import httpx

from app.config import settings
from core.models import ResultCategory, SearchResult
from core.search.ddgr_provider import classify_result, normalize_url
from core.network.proxy import normalize_proxy_environment

logger = logging.getLogger(__name__)
_ENDPOINT = "https://www.google.com/search"
_VIDEO_HINT_RE = re.compile(
    r"第\s*[一二三四五六七八九十百\d]+\s*集|全集|合集|在线观看|在线播放|播放列表|"
    r"完整视频|视频播放|episode|episodes|watch|playlist",
    re.I,
)
_COLLECTION_HINT_RE = re.compile(r"全集|合集|播放列表|playlist|完整剧集", re.I)


class _GoogleResultParser(HTMLParser):
    """从 Google HTML 中提取搜索结果；兼容 h3 外层/内层标签变化。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._anchor_stack: list[str | None] = []
        self._title_depth = 0
        self._current_href: str | None = None
        self._title_parts: list[str] = []
        self.results: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attrs_dict = dict(attrs)
        if tag == "a":
            href = attrs_dict.get("href")
            if href and self._current_href is None:
                self._current_href = href
            self._anchor_stack.append(href)
        elif tag == "h3" and self._current_href:
            self._title_depth += 1

    def handle_startendtag(self, tag: str, attrs) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h3" and self._title_depth:
            self._title_depth -= 1
            if self._title_depth == 0:
                title = "".join(self._title_parts).strip()
                if title and self._current_href:
                    self.results.append((self._current_href, title))
                self._title_parts = []
        elif tag == "a":
            if self._anchor_stack:
                self._anchor_stack.pop()
            if not self._anchor_stack and self._title_depth == 0:
                self._current_href = None
                self._title_parts = []

    def handle_data(self, data: str) -> None:
        if self._title_depth:
            self._title_parts.append(data)


def _unwrap_google_url(raw_url: str) -> str:
    """解开 Google /url?q=... 跳转链接。"""
    parsed = urlparse(raw_url)
    if parsed.path == "/url":
        values = parse_qs(parsed.query)
        raw_url = (values.get("q") or values.get("url") or [raw_url])[0]
    return normalize_url(raw_url)


class GoogleProvider:
    """Google 网页搜索。网页结构或反爬策略变化时会返回空结果，不影响其他源。"""

    def __init__(self, timeout: int | None = None, max_results: int | None = None) -> None:
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results

    def search(self, query: str) -> list[SearchResult]:
        normalize_proxy_environment()
        params = {"q": query, "num": str(min(self.max_results, 20)), "hl": "zh-CN"}
        try:
            response = httpx.get(
                _ENDPOINT,
                params=params,
                timeout=self.timeout,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (X11; Linux x86_64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                },
            )
            response.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("[google] 搜索请求失败：%s", exc)
            return []

        parser = _GoogleResultParser()
        try:
            parser.feed(response.text)
        except Exception:
            logger.exception("[google] HTML 解析失败")
            return []

        # Google 有时返回 HTTP 200 的 consent/异常页面；记录页面特征，
        # 避免把“请求成功”误判为“搜索结果成功”。
        if not parser.results:
            page_lower = response.text[:20000].lower()
            page_type = (
                "consent" if "consent.google" in page_lower or "before you continue" in page_lower
                else "captcha" if "unusual traffic" in page_lower or "recaptcha" in page_lower
                else "markup_changed"
            )
            logger.warning(
                "[google] HTTP %d 但未提取到 h3 结果：页面类型=%s 正文=%d字符 标题标签=%d",
                response.status_code, page_type, len(response.text),
                response.text.lower().count("<h3"),
            )
            logger.debug("[google] 响应 HTML 前 3000 字符：%s", response.text[:3000])

        results: list[SearchResult] = []
        seen: set[str] = set()
        for raw_url, title in parser.results:
            url = _unwrap_google_url(raw_url)
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                continue
            if host == "google.com" or host.endswith(".google.com"):
                continue
            if url in seen:
                continue
            seen.add(url)

            category, platform = classify_result(title, url)
            # Google 的普通网页结果不一定能被平台域名表识别。
            # 将明显的视频/剧集页面先作为候选，最终仍由 yt-dlp 验证。
            if category == ResultCategory.INFO and _VIDEO_HINT_RE.search(f"{title} {parsed.path}"):
                category = (
                    ResultCategory.COLLECTION
                    if _COLLECTION_HINT_RE.search(title)
                    else ResultCategory.RESOURCE
                )
            results.append(SearchResult(
                title=title, url=url, snippet="", source="google",
                category=category, platform=platform,
                raw={"provider": "google"},
            ))
            if len(results) >= self.max_results:
                break

        logger.info("[google] 解析出 %d 条结果", len(results))
        return results
