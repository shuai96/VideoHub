"""降级搜索源：Bing HTML（仅主搜索源无可播放结果时使用）。"""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import quote

import httpx

from app.config import settings
from core.models import SearchResult
from core.search.ddgr_provider import classify_result

logger = logging.getLogger(__name__)

_ITEM_RE = re.compile(
    r'<li class="b_algo".*?<h2[^>]*>\s*<a[^>]*href="(?P<url>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?</h2>'
    r'.*?(?:<p[^>]*>(?P<snippet>.*?)</p>)?', re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")


def _strip(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text)).strip()


class BingProvider:
    def __init__(self, timeout: int | None = None, max_results: int | None = None) -> None:
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results

    def search(self, query: str) -> list[SearchResult]:
        url = f"https://www.bing.com/search?q={quote(query)}&count={self.max_results}"
        try:
            resp = httpx.get(
                url, timeout=self.timeout, follow_redirects=True,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64)"},
            )
            resp.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            # ValueError covers malformed proxy URLs such as socks://...;
            # a search-provider failure must not crash the whole UI.
            logger.warning("Bing 搜索不可用：%s", exc)
            return []

        results = []
        for m in _ITEM_RE.finditer(resp.text):
            link = html.unescape(m.group("url"))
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
        return results
