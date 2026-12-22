"""可选的 Playwright 动态页面采集器。

只处理搜索 Provider 已发现的公开 HTTP(S) URL。浏览器请求被限制在原始主机，
并在导航前执行公网地址校验；不处理登录、验证码、付费墙或 DRM。
安装：pip install 'playwright>=1.48,<2'；优先使用系统已安装的 Chrome/Chromium/Edge。
"""
from __future__ import annotations

import asyncio
import logging
import httpx
from urllib.parse import urlparse

from core.crawler.http_crawler import PageMetadata, HTTPCrawler, _safe_url
from core.browser import BROWSER_USER_AGENT, playwright_launch_kwargs

logger = logging.getLogger(__name__)
_MAX_HTML_BYTES = 2 * 1024 * 1024
_SETTLE_MS = 1200


class PlaywrightCrawler:
    """按需启动无头 Chrome/Chromium，提取 JS 渲染后的公开页面元数据。

    静态爬虫实例复用于公网地址和 robots 检查；浏览器只在批次内启动一次，
    页面上下文则逐 URL 创建并在 finally 中关闭，避免会话状态跨目标复用。
    """

    def __init__(self, *, timeout: float = 20.0, max_pages: int = 10,
                 concurrency: int = 2) -> None:
        """初始化动态采集的超时、任务数和并发上限，并准备静态安全检查器。"""
        self.timeout_ms = max(3000, int(timeout * 1000))
        self.max_pages = max(1, max_pages)
        self.concurrency = max(1, concurrency)
        self._static_guard = HTTPCrawler(timeout=timeout, max_pages=max_pages)

    async def crawl_many(self, urls: list[str]) -> list[PageMetadata]:
        """在一个浏览器进程中并发处理去重后的有限 URL 列表。"""
        unique = list(dict.fromkeys(urls))[:self.max_pages]
        semaphore = asyncio.Semaphore(self.concurrency)
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "动态采集需要可选依赖 Playwright：pip install 'playwright>=1.48,<2' "
                "并确保系统已安装 Chrome/Chromium"
            ) from exc

        async with async_playwright() as playwright:
            # 优先复用系统已安装的 Chrome/Chromium，并把代理环境变量转交给浏览器。
            browser = await playwright.chromium.launch(**playwright_launch_kwargs())
            try:
                async def one(url: str) -> PageMetadata:
                    async with semaphore:
                        return await self._crawl_one(browser, url)
                return await asyncio.gather(*(one(url) for url in unique))
            finally:
                await browser.close()

    async def _crawl_one(self, browser, url: str) -> PageMetadata:
        """为单一来源主机建立隔离上下文，验证请求并提取渲染后的元数据。"""
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("只允许 HTTP(S) 页面 URL")
        await self._static_guard._assert_public_host(parsed.hostname)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        # 动态采集同样执行 robots 检查；不把静态采集的拒绝结果作为浏览器重试理由。
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            if not await self._static_guard._allowed_by_robots(client, origin, url):
                return PageMetadata(url=url, error="robots.txt disallow")
        origin_host = parsed.hostname.lower()
        context = await browser.new_context(
            user_agent=BROWSER_USER_AGENT,
            locale="zh-CN",
            viewport={"width": 1366, "height": 900},
            java_script_enabled=True,
            service_workers="block",
        )
        page = await context.new_page()
        try:
            # 只允许同一主机请求，减少第三方跟踪和跨站请求；每个请求再次校验 DNS。
            async def guard(route):
                """仅放行原始主机的 HTTP(S) 请求，并在每次路由请求时复查 DNS。"""
                request = route.request
                if request.resource_type in {"image", "media", "font"}:
                    await route.abort()
                    return
                target = urlparse(request.url)
                if target.scheme not in {"http", "https"} or (target.hostname or "").lower() != origin_host:
                    await route.abort()
                    return
                try:
                    await self._static_guard._assert_public_host(target.hostname or "")
                except ValueError:
                    await route.abort()
                    return
                await route.continue_()
            await page.route("**/*", guard)
            response = await page.goto(
                url, wait_until="domcontentloaded", timeout=self.timeout_ms
            )
            if response is None:
                return PageMetadata(url=url, error="页面未返回主文档")
            final_url = page.url
            final = urlparse(final_url)
            if final.hostname != origin_host or final.scheme not in {"http", "https"}:
                raise ValueError("拒绝跨域或非 HTTP(S) 页面跳转")
            status = response.status
            if status in (401, 403) or status >= 500:
                return PageMetadata(url=url, final_url=final_url, status_code=status,
                                    error=f"页面访问受限或服务异常：HTTP {status}")
            # 给前端框架留出渲染/写入 meta 的时间。
            await page.wait_for_timeout(_SETTLE_MS)
            html = await page.content()
            if len(html.encode("utf-8")) > _MAX_HTML_BYTES:
                raise ValueError("动态 HTML 超过 2 MiB 上限")
            data = await page.evaluate("""() => {
              const meta = (key) => document.querySelector(
                'meta[property="' + key + '"],meta[name="' + key + '"]'
              )?.content || '';
              const canonical = document.querySelector('link[rel~="canonical"]')?.href || '';
              const jsonld = [...document.querySelectorAll('script[type="application/ld+json"]')]
                .map(node => node.textContent || '').filter(Boolean).slice(0, 20);
              return {
                title: meta('og:title') || document.title || '',
                description: meta('description') || meta('og:description') || '',
                image: meta('og:image') || meta('twitter:image') || '',
                canonical, jsonld
              };
            }""")
            from urllib.parse import urljoin
            return PageMetadata(
                url=url, final_url=final_url, title=data["title"][:500],
                description=data["description"][:4000],
                image=urljoin(final_url, data["image"]) if data["image"] else "",
                canonical_url=data["canonical"][:2000],
                json_ld=data["jsonld"], status_code=status,
            )
        except Exception as exc:
            logger.warning("Playwright 页面采集失败 url=%s error=%s", _safe_url(url), exc)
            return PageMetadata(url=url, final_url=page.url, error=str(exc))
        finally:
            await context.close()
