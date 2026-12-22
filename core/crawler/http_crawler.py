"""安全的轻量级 HTTP 页面采集器。

仅采集用户已通过搜索 Provider 发现的公开 URL。默认不执行 JavaScript；
动态页面应由单独的可选浏览器适配器处理。此模块不是访问控制绕过器。
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

logger = logging.getLogger(__name__)
_USER_AGENT = "VideoHub/0.1 (+public metadata crawler)"
_MAX_BODY_BYTES = 2 * 1024 * 1024
_MAX_REDIRECTS = 5


@dataclass(slots=True)
class PageMetadata:
    """从公开 HTML 元标签提取的最小元数据 DTO。"""

    url: str
    final_url: str = ""
    title: str = ""
    description: str = ""
    image: str = ""
    canonical_url: str = ""
    json_ld: list[str] = field(default_factory=list)
    status_code: int = 0
    error: str = ""


class _MetadataParser(HTMLParser):
    """只读取元数据标签，不执行页面脚本或加载页面资源。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.meta: dict[str, str] = {}
        self.canonical = ""
        self.json_ld: list[str] = []
        self.in_json_ld = False

    def handle_starttag(self, tag: str, attrs) -> None:
        values = {str(k).lower(): str(v or "") for k, v in attrs}
        if tag.lower() == "title":
            self.in_title = True
        elif tag.lower() == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "").strip()
            if key and content:
                self.meta.setdefault(key, content)
        elif tag.lower() == "link" and "canonical" in values.get("rel", "").lower():
            self.canonical = values.get("href", "")
        elif tag.lower() == "script" and values.get("type", "").lower() == "application/ld+json":
            self.in_json_ld = True
            self.json_ld.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self.in_title = False
        elif tag.lower() == "script" and self.in_json_ld:
            self.in_json_ld = False

    def handle_data(self, data: str) -> None:
        if self.in_title and data.strip():
            self.title_parts.append(data.strip())
        if self.in_json_ld and self.json_ld:
            self.json_ld[-1] += data


class HTTPCrawler:
    """具备 robots 检查、域名并发限制和 SSRF 基础防护的静态采集器。

    实例内缓存 robots 解析结果和按主机建立的信号量；一次 crawl 请求在每次
    重定向后都会重新验证目标主机，且只读取受大小上限约束的 HTML 元数据。
    """

    def __init__(self, *, concurrency: int = 4, per_host: int = 1,
                 timeout: float = 12.0, max_pages: int = 30) -> None:
        """建立本实例的并发上限、单主机上限和 robots 结果缓存。"""
        self.concurrency = max(1, concurrency)
        self.per_host = max(1, per_host)
        self.timeout = timeout
        self.max_pages = max(1, max_pages)
        self._robots: dict[str, RobotFileParser | None] = {}
        self._host_locks: dict[str, asyncio.Semaphore] = {}

    async def crawl_many(self, urls: list[str]) -> list[PageMetadata]:
        """并发采集去重后最多 max_pages 个页面；单页异常会作为结果保留。

        全局 semaphore 限制同一批任务的总并发，主机 semaphore 则在 crawl()
        内针对具体请求节流；结果按任务完成次序追加，不保证与输入次序相同。
        """
        semaphore = asyncio.Semaphore(self.concurrency)
        unique = list(dict.fromkeys(urls))[:self.max_pages]
        results: list[PageMetadata] = []

        async def worker(url: str) -> None:
            async with semaphore:
                try:
                    results.append(await self.crawl(url))
                except Exception as exc:  # 采集器边界：容忍单站点失败
                    logger.warning("页面采集失败 url=%s error=%s", _safe_url(url), exc)
                    results.append(PageMetadata(url=url, error=str(exc)))

        async with asyncio.TaskGroup() as group:
            for url in unique:
                group.create_task(worker(url))
        return results

    async def crawl(self, url: str) -> PageMetadata:
        """抓取一个 HTTP(S) 页面并提取标题、描述、图片、canonical 与 JSON-LD。

        每一跳均经公网地址校验和 robots 规则检查；重定向不由 HTTP 客户端
        自动跟随，便于在请求下一目标前重新执行这些限制。
        """
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("只允许 HTTP(S) 页面 URL")
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout),
            follow_redirects=False,
            headers={"User-Agent": _USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        ) as client:
            current = url
            response: httpx.Response | None = None
            for hop in range(_MAX_REDIRECTS + 1):
                parsed = urlparse(current)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise ValueError("只允许 HTTP(S) 页面 URL")
                await self._assert_public_host(parsed.hostname)
                origin = f"{parsed.scheme}://{parsed.netloc}"
                host_lock = self._host_locks.setdefault(
                    parsed.netloc, asyncio.Semaphore(self.per_host)
                )
                async with host_lock:
                    # robots 查询与页面 GET 共用主机并发槽，避免同一主机请求突增。
                    if not await self._allowed_by_robots(client, origin, current):
                        return PageMetadata(url=url, final_url=current,
                                            error="robots.txt disallow")
                    response = await client.get(current)
                if not response.is_redirect:
                    break
                location = response.headers.get("location", "")
                if not location:
                    break
                target = urljoin(current, location)
                logger.info("页面重定向（第 %d 跳）：%s -> %s",
                            hop + 1, _safe_url(current), _safe_url(target))
                current = target
            else:
                raise ValueError("重定向次数超过上限")
            if response is None:
                raise ValueError("未获取到页面响应")

            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                return PageMetadata(url=url, final_url=str(response.url),
                                    status_code=response.status_code,
                                    error="非 HTML 页面")
            body = response.content
            # 检查响应实体大小后才交给 HTMLParser，避免处理超大页面。
            if len(body) > _MAX_BODY_BYTES:
                raise ValueError("HTML 响应超过 2 MiB 上限")
            parser = _MetadataParser()
            parser.feed(body.decode(response.encoding or "utf-8", errors="replace"))
            meta = parser.meta
            title = " ".join(parser.title_parts).strip()
            description = (meta.get("description") or meta.get("og:description")
                           or meta.get("twitter:description") or "")
            image = meta.get("og:image") or meta.get("twitter:image") or ""
            canonical = urljoin(str(response.url), parser.canonical) if parser.canonical else ""
            image_url = urljoin(str(response.url), image) if image else ""
            return PageMetadata(
                url=url, final_url=str(response.url),
                title=meta.get("og:title") or title,
                description=description, image=image_url,
                canonical_url=canonical, json_ld=parser.json_ld,
                status_code=response.status_code,
            )

    async def _allowed_by_robots(self, client: httpx.AsyncClient,
                                 origin: str, url: str) -> bool:
        """按 origin 缓存 robots 决策；不可读取或非 404/410 时采取拒绝策略。"""
        if origin not in self._robots:
            robots = RobotFileParser()
            try:
                response = await client.get(f"{origin}/robots.txt")
                if response.status_code == 200:
                    robots.parse(response.text.splitlines())
                    self._robots[origin] = robots
                else:
                    # 只有明确的 404/410 才视为未发布 robots 文件；
                    # 401/403/5xx 等状态采取 fail-closed，避免误采集。
                    if response.status_code in (404, 410):
                        parser = RobotFileParser()
                        parser.parse([])
                        self._robots[origin] = parser
                    else:
                        self._robots[origin] = None
            except httpx.HTTPError:
                logger.info("robots.txt 不可读取，跳过采集：%s", origin)
                self._robots[origin] = None
        robots = self._robots[origin]
        return bool(robots and robots.can_fetch(_USER_AGENT, url))

    @staticmethod
    async def _assert_public_host(host: str) -> None:
        """拒绝 IP 字面量私网和解析到非公网地址的主机，降低 SSRF 风险。"""
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                records = await asyncio.to_thread(
                    socket.getaddrinfo, host, None, type=socket.SOCK_STREAM
                )
                addresses = [ipaddress.ip_address(record[4][0]) for record in records]
            except OSError as exc:
                raise ValueError(f"域名解析失败：{host}") from exc
        if not addresses:
            raise ValueError(f"拒绝访问非公网地址：{host}")

        def _dangerous(address: ipaddress._BaseAddress) -> bool:
            return (address.is_loopback or address.is_link_local
                    or address.is_unspecified or address.is_multicast
                    or address.is_reserved)

        # 部分网络环境下 DNS 会同时返回公网 IPv4 和被污染的保留 IPv6 记录；
        # 只要存在真实公网地址且没有回环/链路本地/保留地址，就允许访问。
        has_global = any(
            address.is_global and not _dangerous(address) for address in addresses
        )
        if not has_global or any(_dangerous(address) for address in addresses):
            raise ValueError(f"拒绝访问非公网地址：{host}")


def _safe_url(url: str) -> str:
    """日志中只记录 scheme/host/path，避免泄露签名查询参数。"""
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
