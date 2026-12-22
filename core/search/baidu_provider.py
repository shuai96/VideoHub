"""百度千帆 Web Search API provider。"""
from __future__ import annotations
import logging
import httpx
from app.config import settings
from app.secrets import get_baidu_api_key
from core.models import ResultCategory, SearchResult
from core.search.ddgr_provider import classify_result, normalize_url
from core.network.proxy import normalize_proxy_environment

logger = logging.getLogger(__name__)
_ENDPOINT = "https://qianfan.baidubce.com/v2/ai_search/web_search"

class BaiduProvider:
    def __init__(self, timeout: int | None = None, max_results: int | None = None,
                 api_key: str | None = None) -> None:
        self.timeout = timeout or settings.search_timeout
        self.max_results = max(1, min(max_results or settings.search_max_results, 50))
        self._api_key = api_key

    @property
    def is_configured(self) -> bool:
        return bool((self._api_key if self._api_key is not None else get_baidu_api_key()).strip())

    def search(self, query: str) -> list[SearchResult]:
        normalize_proxy_environment()
        api_key = (self._api_key if self._api_key is not None else get_baidu_api_key()).strip()
        if not api_key:
            return []
        payload = {
            "messages": [{"role": "user", "content": query}],
            "search_source": "baidu_search_v2",
            "edition": "standard",
            "resource_type_filter": [
                {"type": "web", "top_k": self.max_results},
                {"type": "video", "top_k": min(self.max_results, 10)},
            ],
        }
        try:
            response = httpx.post(
                _ENDPOINT, json=payload, timeout=self.timeout,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("[baidu] 搜索请求失败：%s", exc)
            return []
        results: list[SearchResult] = []
        seen: set[str] = set()
        for item in data.get("references") or []:
            if not isinstance(item, dict):
                continue
            video = item.get("video") if isinstance(item.get("video"), dict) else {}
            url = item.get("url") or video.get("url") or ""
            title = str(item.get("title") or "").strip()
            if not url or not title:
                continue
            url = normalize_url(str(url))
            if not url.startswith(("http://", "https://")) or url in seen:
                continue
            seen.add(url)
            snippet = str(item.get("snippet") or item.get("content") or "")
            category, platform = classify_result(title, url, snippet)
            if item.get("type") == "video":
                category = ResultCategory.RESOURCE
            results.append(SearchResult(title=title, url=url, snippet=snippet,
                source="baidu", category=category, platform=platform, raw=item))
            if len(results) >= self.max_results:
                break
        logger.info("[baidu] 解析出 %d 条结果", len(results))
        return results
