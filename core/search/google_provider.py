"""Google 网页搜索 Provider（无 API Key，best-effort HTML 解析 + 无头浏览器回退）。

Google 现在对无 JS 的 HTTP 请求返回 enablejs 过渡页，并对结果链接使用
`/goto?url=...` 加密跳转。Provider 的处理流程：
1. 先用 httpx + 已建立的浏览器 Cookie 会话快速请求；
2. 遇到 enablejs 过渡页时，用无头浏览器执行一次搜索建立会话并提取结果；
3. 结果中的 `/goto?url=` 链接通过 Google 302 解析回真实目标地址并缓存。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from threading import BoundedSemaphore, Lock
import re
import sys
import time
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import httpx

from app.config import settings
from core.models import ResultCategory, SearchResult
from core.search.ddgr_provider import classify_result, normalize_url
from core.network.proxy import normalize_proxy_environment

logger = logging.getLogger(__name__)
_ENDPOINT = "https://www.google.com/search"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
_VIDEO_HINT_RE = re.compile(
    r"第\s*[一二三四五六七八九十百\d]+\s*[集话話]|全集|合集|在线观看|在线播放|播放列表|"
    r"線上看|线上看|在线看|完整版|完整视频|视频播放|"
    r"episode|episodes|watch|playlist|full\s*episode|\bep\s*\d+",
    re.I,
)
_COLLECTION_HINT_RE = re.compile(r"全集|合集|播放列表|playlist|完整剧集|完整版", re.I)

_JS_RETRY_MARKERS = (
    re.compile(r'<meta[^>]+content\s*=\s*["\'][^"\']*/httpservice/retry/enablejs', re.I),
    re.compile(r"<noscript[^>]*>.{0,400}?/httpservice/retry/enablejs", re.I | re.S),
)
_CONSENT_RE = re.compile(r"consent\.google\.|before you continue to google", re.I)
_CAPTCHA_RE = re.compile(r"unusual traffic|captcha-form|g-recaptcha|<title>\s*sorry", re.I)
_RESULT_LINK_MAX = 40


def _classify_google_page(html: str, final_url: str = "") -> str:
    """识别 Google HTTP 200 响应中的过渡页、限制页和未知页面。

    结果页的内联脚本也会出现 `/sorry/`、`enablejs` 等字样，因此必须看
    最终 URL、meta refresh/noscript 结构，不能对整个正文做子串匹配。
    """
    url_lower = (final_url or "").lower()
    path = urlparse(url_lower).path
    if "/sorry" in path:
        return "captcha"
    if "consent.google." in url_lower:
        return "consent"
    head = html[:12000]
    sample = head.lower()
    if _CONSENT_RE.search(sample):
        return "consent"
    if _CAPTCHA_RE.search(sample):
        return "captcha"
    if any(pattern.search(head) for pattern in _JS_RETRY_MARKERS):
        return "javascript_required"
    return "search_results_or_unknown"


@dataclass
class _BrowserResult:
    """单次浏览器搜索的页面快照、Cookie、提取链接及点击解析计数。"""

    html: str
    cookies: dict[str, str]
    final_url: str = ""
    status: int = 0
    links: list[tuple[str, str]] = field(default_factory=list)
    resolved: int = 0
    clicked: int = 0


def _browser_search_page(search_url: str, *, timeout: float,
                         max_links: int, max_resolve: int) -> _BrowserResult:
    """在真实浏览器会话中打开 Google 结果页，并点击结果链接取回目标 URL。

    直接请求 `/goto?url=` 在 Google 风控下会返回延迟几十秒的挑战页；
    真实点击会立即 302 到目标站。每个浏览器上下文可稳定解析前 4 条，
    之后停止点击并保留未解析结果，避免继续触发限制。
    """
    from playwright.sync_api import sync_playwright

    from core.browser import (
        BROWSER_USER_AGENT,
        _block_heavy_route,
        playwright_launch_kwargs,
    )

    pairs: list[tuple[str, str]] = []
    # macOS 上用 Cmd 点击，其他平台用 Ctrl 点击在新标签页打开目标链接。
    open_modifier = "Meta" if sys.platform == "darwin" else "Control"
    resolved = 0
    clicked = 0
    html = ""
    final_url = ""
    cookies: dict[str, str] = {}
    response = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**playwright_launch_kwargs())
        try:
            context = browser.new_context(
                locale="zh-CN", user_agent=BROWSER_USER_AGENT,
                viewport={"width": 1366, "height": 900},
            )
            context.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
            )
            context.route("**/*", _block_heavy_route)
            page = context.new_page()
            response = page.goto(
                search_url, wait_until="domcontentloaded", timeout=int(timeout * 1000)
            )
            try:
                page.wait_for_selector(
                    "h3", state="attached",
                    timeout=int(min(timeout, 8.0) * 1000),
                )
            except Exception:  # noqa: BLE001 - 可能是验证码/同意页，读取当前 DOM 分类
                logger.info("[google] 结果页未在限定时间内出现 h3，按当前页面内容分类")
            html = page.content()
            final_url = page.url
            cookies = {
                c["name"]: c.get("value", "")
                for c in context.cookies() if c.get("name")
            }
            # 用真实 DOM 顺序给每个标题链接编号，便于后续可信点击。
            raw_links = page.evaluate("""() => {
              const seen = new Set(); const out = [];
              document.querySelectorAll('a').forEach((a) => {
                const h = a.querySelector('h3');
                if (!h || !a.href || seen.has(a.href)) return;
                seen.add(a.href);
                a.setAttribute('data-vh-idx', String(out.length));
                out.push({href: a.href, title: (h.innerText || '').trim()});
              });
              return out;
            }""")
            for index, item in enumerate(raw_links[:max_links]):
                href = str(item.get("href") or "").strip()
                title = str(item.get("title") or "").strip()
                if not href or not title:
                    continue
                offline = _offline_destination(href)
                if offline:
                    pairs.append((offline, title))
                    resolved += 1
                    continue
                if clicked >= max_resolve:
                    continue
                clicked += 1
                target = ""
                try:
                    with context.expect_page(timeout=2500) as page_info:
                        page.locator(
                            f'a[data-vh-idx="{index}"]'
                        ).first.click(modifiers=[open_modifier], timeout=2000,
                                      no_wait_after=True)
                    popup = page_info.value
                    for _ in range(15):
                        candidate = popup.url or ""
                        if (candidate and candidate != "about:blank"
                                and not _is_google_url(candidate)):
                            target = candidate
                            break
                        popup.wait_for_timeout(100)
                    try:
                        popup.close()
                    except Exception:  # noqa: BLE001
                        pass
                except Exception:  # noqa: BLE001 - 点击额度耗尽或弹窗失败
                    logger.info("[google] 第 %d 条结果点击解析未返回目标，停止继续点击",
                                index + 1)
                    break
                if target:
                    pairs.append((normalize_url(target), title))
                    resolved += 1
                else:
                    break
        finally:
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass

    status = response.status if response is not None else 0
    return _BrowserResult(
        html=html, cookies=cookies, final_url=final_url, status=status,
        links=pairs, resolved=resolved, clicked=clicked,
    )


def _offline_destination(href: str) -> str:
    """不解网即可得到目标地址的链接（直链或旧式 /url?q=http...）。"""
    absolute = urljoin("https://www.google.com/", href)
    parsed = urlparse(absolute)
    host = (parsed.hostname or "").lower()
    if parsed.scheme in ("http", "https") and host and not _is_google_internal(host):
        return normalize_url(absolute)
    if _is_google_internal(host) and parsed.path == "/url":
        values = parse_qs(parsed.query)
        for key in ("q", "url"):
            value = (values.get(key) or [""])[0]
            if value.startswith(("http://", "https://")):
                return normalize_url(value)
    return ""


def _is_google_url(url: str) -> bool:
    try:
        return _is_google_internal((urlparse(url).hostname or "").lower())
    except ValueError:
        return False


def _render_with_browser(url: str, timeout: float) -> _BrowserResult:
    """用无头浏览器执行 Google 搜索并解析结果链接（便于单测替换）。"""
    return _browser_search_page(
        url, timeout=timeout,
        max_links=max(settings.search_max_results, 10),
        max_resolve=settings.google_max_resolve_links,
    )


class _GoogleResultParser(HTMLParser):
    """从 Google HTML 中提取搜索结果；兼容 h3 外层/内层标签变化。"""

    def __init__(self) -> None:
        """初始化 anchor 栈，以追踪 h3 位于链接内部或链接包裹 h3 的结构。"""
        super().__init__(convert_charrefs=True)
        self._anchor_stack: list[str | None] = []
        self._title_depth = 0
        self._current_href: str | None = None
        self._title_parts: list[str] = []
        self.results: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        """记录当前链接，并在标题 h3 出现时开始收集其文本。"""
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
        """在 h3 结束时提交标题/链接对，在最外层 a 结束时清空状态。"""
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
    """解开旧版 Google /url?q=... 跳转链接（新式 /goto 需网络解析）。"""
    resolved = urljoin("https://www.google.com/", raw_url or "")
    parsed = urlparse(resolved)
    host = (parsed.hostname or "").lower()
    if (host == "google.com" or host.endswith(".google.com")
            or host.startswith("www.google.")) and parsed.path == "/url":
        values = parse_qs(parsed.query)
        resolved = (values.get("q") or values.get("url") or [resolved])[0]
    return normalize_url(resolved)


def _is_google_internal(host: str) -> bool:
    return (
        host == "google.com" or host.endswith(".google.com")
        or host.startswith("google.") or ".google." in host
        or host in {"gstatic.com", "googleusercontent.com"}
        or host.endswith(".gstatic.com") or host.endswith(".googleusercontent.com")
    )


class GoogleProvider:
    """Google 网页搜索；HTTP 命中 JS 过渡页时改用真实浏览器会话。"""

    def __init__(self, timeout: int | None = None, max_results: int | None = None,
                 browser_fallback: bool | None = None) -> None:
        """初始化 HTTP/浏览器回退设置及批次熔断、共享并发控制状态。"""
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results
        self.browser_fallback = (
            settings.google_browser_fallback
            if browser_fallback is None else bool(browser_fallback)
        )
        self._batch_lock = Lock()
        self._state_lock = Lock()
        # 浏览器实例较重：限制同一轮搜索中并发启动的 Google 浏览器数量。
        self._concurrency = BoundedSemaphore(
            max(1, min(int(settings.google_browser_concurrency), 8))
        )
        self._batch_disabled_reason: str | None = None
        self._direct_http_disabled = False

    def begin_search_batch(self) -> None:
        """开始一轮搜索；仅在新一轮开始时清除本轮熔断状态。"""
        with self._batch_lock:
            self._batch_disabled_reason = None
        with self._state_lock:
            self._direct_http_disabled = False

    @property
    def is_available(self) -> bool:
        """当前搜索批次是否仍允许发起 Google 请求。"""
        with self._batch_lock:
            return self._batch_disabled_reason is None

    def _disable_for_batch(self, reason: str) -> None:
        """以锁保护本轮熔断原因；首个触发原因用于日志，后续请求被跳过。"""
        with self._batch_lock:
            if self._batch_disabled_reason is None:
                self._batch_disabled_reason = reason
                logger.warning(
                    "[google] 本轮搜索已熔断：reason=%s；跳过剩余 Google 查询，"
                    "其他 Provider 不受影响",
                    reason,
                )

    # ---------- 请求 ----------

    def _params(self, query: str) -> dict[str, str]:
        """生成 HTTP 和浏览器共用的搜索参数，并限制单页结果数。"""
        return {"q": query, "num": str(min(self.max_results, 20)), "hl": "zh-CN"}

    def _http_search(self, query: str, cookies: dict[str, str] | None
                     ) -> tuple[str, str]:
        """通过 HTTP 获取页面正文及页面类型；请求错误以空正文和状态标记返回。"""
        normalize_proxy_environment()
        try:
            response = httpx.get(
                _ENDPOINT,
                params=self._params(query),
                timeout=self.timeout,
                follow_redirects=True,
                headers=_HEADERS,
                cookies=cookies or None,
            )
            response.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("[google] 搜索请求失败：%s", exc)
            return "", "request_failed"
        return response.text, _classify_google_page(
            response.text, str(getattr(response, "url", "") or "")
        )

    def _browser_search(self, query: str) -> _BrowserResult | None:
        """调用浏览器回退；浏览器依赖或页面启动失败只影响本 Provider。"""
        url = f"{_ENDPOINT}?{urlencode(self._params(query))}"
        logger.info("[google] 启动无头浏览器执行搜索（含点击解析目标链接）：%s", query)
        started = time.monotonic()
        try:
            rendered = _render_with_browser(
                url, timeout=min(float(self.timeout), float(settings.browser_timeout))
            )
        except Exception as exc:  # noqa: BLE001 - 浏览器不可用时降级到其他 Provider
            logger.warning("[google] 无头浏览器搜索失败：%s", exc)
            return None
        logger.info(
            "[google] 浏览器搜索完成：%.2fs html=%d字符 取回链接=%d条 点击=%d次 final=%s",
            time.monotonic() - started, len(rendered.html),
            len(rendered.links), rendered.clicked, rendered.final_url[:120],
        )
        return rendered

    # ---------- 链接解析（旧式 HTTP 直出页） ----------

    def _resolve_offline(self, raw_results: list[tuple[str, str]]
                         ) -> list[tuple[str, str]]:
        """只解开可从链接本身还原的地址，不对新式 Google 跳转发起请求。"""
        resolved: list[tuple[str, str]] = []
        for href, title in raw_results:
            target = _offline_destination(href)
            if not target:
                candidate = _unwrap_google_url(href)
                if candidate and not _is_google_url(candidate):
                    target = candidate
            if target:
                resolved.append((target, title))
        return resolved

    # ---------- 主流程 ----------

    def search(self, query: str) -> list[SearchResult]:
        """在并发额度内执行一次搜索；进入队列后会再次检查批次熔断状态。"""
        if not self.is_available:
            logger.info("[google] 本轮已熔断，跳过查询：%s", query)
            return []
        # 限制并发浏览器数量；拿到信号量后再次检查熔断状态，避免异常后继续排队。
        with self._concurrency:
            if not self.is_available:
                logger.info("[google] 本轮已熔断，跳过查询：%s", query)
                return []
            return self._search_once(query)

    def _search_once(self, query: str) -> list[SearchResult]:
        """按 HTTP 直出、必要时浏览器回退的顺序执行单次搜索。

        Google 同意页/验证码会熔断本轮；HTTP 直连遇 enablejs 时记住状态，
        避免同批后续请求重复尝试已知无效的路径。
        """
        if not self._direct_http_disabled:
            html, page_type = self._http_search(query, None)
            if page_type == "search_results_or_unknown" and "<h3" in html.lower():
                parser = _GoogleResultParser()
                try:
                    parser.feed(html)
                except Exception:
                    logger.exception("[google] HTML 解析失败")
                    return []
                if parser.results:
                    offline = self._resolve_offline(parser.results)
                    # 结果页里还夹带“设置/高级搜索”等 Google 内部导航链接，
                    # 它们不参与结果，也不应被当作需要浏览器还原的加密链接。
                    unresolved = 0
                    for href, _ in parser.results:
                        if _offline_destination(href):
                            continue
                        absolute = urljoin("https://www.google.com/", href)
                        host = (urlparse(absolute).hostname or "").lower()
                        if _is_google_internal(host) and urlparse(absolute).path in {
                            "/goto", "/url",
                        }:
                            unresolved += 1
                    if unresolved == 0:
                        logger.info("[google] HTTP 直连解析出 %d 条结果（%d 字符）",
                                    len(offline), len(html))
                        return self._build_results(offline, len(parser.results))
                    logger.info("[google] HTTP 直连结果含加密跳转（%d 条待还原），"
                                "改用浏览器解析", unresolved)
            elif page_type == "search_results_or_unknown":
                logger.warning(
                    "[google] HTTP 200 但未提取到 h3 结果：页面类型=markup_changed "
                    "正文=%d字符 标题标签=%d",
                    len(html), html.lower().count("<h3"),
                )
                logger.debug("[google] 响应 HTML 前 3000 字符：%s", html[:3000])
                return []
            elif page_type in {"consent", "captcha"}:
                self._disable_for_batch(page_type)
                logger.warning(
                    "[google] 搜索未执行：页面类型=%s 正文=%d字符；继续使用其他 Provider",
                    page_type, len(html),
                )
                return []

            if page_type != "javascript_required" and html:
                logger.warning(
                    "[google] 搜索未执行：页面类型=%s HTTP=200 正文=%d字符；"
                    "继续使用其他 Provider", page_type, len(html),
                )
                return []
            if not self.browser_fallback:
                logger.warning("[google] 页面类型=%s 且未启用浏览器回退，跳过查询",
                               page_type)
                return []
            with self._state_lock:
                # HTTP 不适用于当前会话时，只在本批次后续请求中禁用直连路径。
                self._direct_http_disabled = True
            logger.info("[google] HTTP 直连未直接返回结果（页面类型=%s），"
                        "改用无头浏览器执行搜索", page_type)

        rendered = self._browser_search(query)
        if rendered is None:
            if page_type == "javascript_required":
                # 浏览器也不可用时不再对剩余查询重复耗时尝试。
                self._disable_for_batch(page_type)
                logger.warning(
                    "[google] 页面类型=%s 的浏览器回退失败，跳过该响应并熔断本轮查询",
                    page_type,
                )
            return []
        page_type = _classify_google_page(rendered.html, rendered.final_url)
        if page_type != "search_results_or_unknown":
            if page_type in {"javascript_required", "consent", "captcha"}:
                self._disable_for_batch(page_type)
            logger.warning(
                "[google] 浏览器搜索结果未执行：页面类型=%s 正文=%d字符；"
                "继续使用其他 Provider", page_type, len(rendered.html),
            )
            return []
        if not rendered.links:
            logger.warning(
                "[google] 浏览器已打开结果页，但未取回目标链接（html=%d字符 点击=%d次）；"
                "可能需要人工验证或结果页标记变化",
                len(rendered.html), rendered.clicked,
            )
            return []
        logger.info("[google] 浏览器解析出 %d 条结果（点击 %d 次）",
                    len(rendered.links), rendered.clicked)
        return self._build_results(rendered.links, len(rendered.links))

    def _build_results(self, pairs: list[tuple[str, str]],
                       raw_count: int) -> list[SearchResult]:
        """校验目标为外部 HTTP(S) URL，过滤 Google 内链并映射结果类别。"""
        results: list[SearchResult] = []
        seen: set[str] = set()
        for url, title in pairs:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("http", "https") or not host:
                continue
            if _is_google_internal(host):
                continue
            if url in seen:
                continue
            seen.add(url)

            category, platform = classify_result(title, url)
            if category == ResultCategory.INFO and _VIDEO_HINT_RE.search(
                f"{title} {unquote(parsed.path)}"
            ):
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

        logger.info("[google] 解析出 %d 条结果（原始 %d 条）", len(results), raw_count)
        return results
