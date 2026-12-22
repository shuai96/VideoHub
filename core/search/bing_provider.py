"""降级搜索源：Bing HTML（仅主搜索源无可播放结果时使用）。"""
from __future__ import annotations

import html
import logging
import re
import time
from urllib.parse import quote

import httpx

from app.config import settings
from core.models import SearchResult
from core.search.ddgr_provider import classify_result, normalize_url
from core.network.proxy import normalize_proxy_environment

logger = logging.getLogger(__name__)

_ITEM_RE = re.compile(
    r'<li class="b_algo".*?<h2[^>]*>\s*<a[^>]*href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?</h2>'
    r'.*?(?:<p[^>]*>(?P<snippet>.*?)</p>)?', re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text)).strip()


class BingProvider:
    """通过 Bing 搜索 HTML 获取候选链接的降级 Provider。"""

    def __init__(self, timeout: int | None = None, max_results: int | None = None) -> None:
        """采用全局搜索超时和数量配置，可由调用参数覆盖。"""
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results

    def search(self, query: str, first: int = 1) -> list[SearchResult]:
        """请求一页 Bing 结果，网络 HTTP 错误最多短暂重试一次。

        从页面列表项中提取 URL、标题和摘要；畸形代理配置等 ValueError
        不做重试，以免相同配置错误反复等待。
        """
        normalize_proxy_environment()
        url = (f"https://www.bing.com/search?q={quote(query)}"
               f"&count={self.max_results}&first={max(1, first)}")
        logger.info("[bing] 请求：%s（超时 %ss）", url, self.timeout)
        started = time.monotonic()
        resp = None
        for attempt in range(2):
            try:
                resp = httpx.get(
                    url, timeout=self.timeout, follow_redirects=True,
                    headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"},
                )
                resp.raise_for_status()
                break
            except (httpx.HTTPError, ValueError) as exc:
                # ValueError covers malformed proxy URLs such as socks://...;
                # retry once for transient network failures, but not malformed proxy configuration.
                logger.warning("[bing] 请求失败（耗时 %.2fs）：%s", time.monotonic() - started, exc)
                if attempt == 0 and isinstance(exc, httpx.HTTPError):
                    time.sleep(0.5)
                    continue
                return []

        logger.info("[bing] 响应：状态码=%d 耗时=%.2fs 正文=%d字符",
                    resp.status_code, time.monotonic() - started, len(resp.text))
        logger.debug("[bing] 响应正文全文：\n%s", resp.text)

        results = []
        for m in _ITEM_RE.finditer(resp.text):
            link = normalize_url(html.unescape(m.group("url")))
            title = _strip(m.group("title"))
            snippet = _strip(m.group("snippet") or "")
            if not link.startswith("http") or not title:
                continue
            category, platform = classify_result(title, link, snippet)
            results.append(SearchResult(
                title=title, url=link, snippet=snippet, source="bing",
                category=category, platform=platform,
            ))
            if len(results) >= self.max_results:
                break
        logger.info("[bing] 解析出 %d 条结果", len(results))
        return results
