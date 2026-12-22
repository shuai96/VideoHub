"""Google 网页搜索 Provider（无 API Key，best-effort HTML 解析）。"""
from __future__ import annotations

import logging
from threading import Lock
import re
from html.parser import HTMLParser
from html import unescape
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

_JS_RETRY_MARKERS = ("/httpservice/retry/enablejs",)
_CONSENT_MARKERS = ("consent.google.", "before you continue")
_CAPTCHA_MARKERS = ("unusual traffic", "recaptcha", "/sorry/")


def _classify_google_page(html: str) -> str:
    """识别 Google HTTP 200 响应中的过渡页、限制页和未知页面。"""
    sample = html[:50000].lower()
    if any(marker in sample for marker in _CONSENT_MARKERS):
        return "consent"
    if any(marker in sample for marker in _CAPTCHA_MARKERS):
        return "captcha"
    if (
        any(marker in sample for marker in _JS_RETRY_MARKERS)
        or ("<noscript" in sample and "http-equiv" in sample
            and "refresh" in sample)
    ):
        return "javascript_required"
    return "search_results_or_unknown"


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
                title = unescape("".join(self._title_parts)).strip()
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
    """Google 网页搜索；无法识别的响应明确降级，不影响其他搜索源。"""

    def __init__(self, timeout: int | None = None, max_results: int | None = None) -> None:
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results
        self._batch_lock = Lock()
        self._request_lock = Lock()
        self._batch_disabled_reason: str | None = None

    def begin_search_batch(self) -> None:
        """开始一轮搜索；仅在新一轮开始时清除本轮熔断状态。"""
        with self._batch_lock:
            self._batch_disabled_reason = None

    @property
    def is_available(self) -> bool:
        """当前搜索批次是否仍允许发起 Google 请求。"""
        with self._batch_lock:
            return self._batch_disabled_reason is None

    def _disable_for_batch(self, reason: str) -> None:
        with self._batch_lock:
            if self._batch_disabled_reason is None:
                self._batch_disabled_reason = reason
                logger.warning(
                    "[google] 本轮搜索已熔断：reason=%s；跳过剩余 Google 查询，"
                    "其他 Provider 不受影响",
                    reason,
                )

    def search(self, query: str) -> list[SearchResult]:
        # 串行化 Google 请求：避免同一轮多个变体同时发出请求，
        # 使首次异常响应可以在后续请求开始前打开熔断器。
        with self._request_lock:
            if not self.is_available:
                logger.info("[google] 本轮已熔断，跳过查询：%s", query)
                return []
            return self._search_once(query)

    def _search_once(self, query: str) -> list[SearchResult]:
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

        page_type = _classify_google_page(response.text)
        if page_type != "search_results_or_unknown":
            if page_type in {"javascript_required", "consent", "captcha"}:
                self._disable_for_batch(page_type)
            logger.warning(
                "[google] 搜索未执行：页面类型=%s HTTP=%d 正文=%d字符；"
                "跳过该响应并继续使用其他 Provider",
                page_type, response.status_code, len(response.text),
            )
            return []

        parser = _GoogleResultParser()
        try:
            parser.feed(response.text)
        except Exception:
            logger.exception("[google] HTML 解析失败")
            return []

        if not parser.results:
            logger.warning(
                "[google] HTTP %d 但未提取到 h3 结果：页面类型=markup_changed "
                "正文=%d字符 标题标签=%d",
                response.status_code, len(response.text),
                response.text.lower().count("<h3"),
            )
            logger.debug("[google] 响应 HTML 前 3000 字符：%s", response.text[:3000])
            return []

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
