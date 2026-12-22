"""无头浏览器启动适配（Google 搜索与动态页面采集共用）。

Chrome 不读取 HTTP(S)_PROXY 等环境变量，且默认会暴露自动化特征；
这里统一解析代理、定位系统 Chrome/Chromium/Edge 并给出 Playwright 启动参数，
避免 Google 搜索和动态采集各自重复实现。
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from app.config import PROJECT_ROOT, settings

logger = logging.getLogger(__name__)

# 与 Playwright/Chrome 的真实桌面 UA 保持一致，避免被站点按 HeadlessChrome 识别。
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
_BROWSER_NAMES = (
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
    "microsoft-edge", "microsoft-edge-stable", "chrome",
)


def browser_proxy() -> str | None:
    """按 HTTPS、ALL、HTTP 的优先级读取代理并转换为浏览器参数格式。

    无效或不支持的变量只记录告警并继续尝试后续变量；凭据和代理地址原样
    保留，返回值供 Playwright ``proxy.server`` 使用。
    """
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy",
                 "HTTP_PROXY", "http_proxy"):
        value = (os.environ.get(name) or "").strip()
        if not value:
            continue
        try:
            parsed = urlsplit(value)
        except ValueError:
            logger.warning("浏览器忽略格式错误的代理变量：%s", name)
            continue
        scheme = parsed.scheme.lower()
        if scheme == "socks":
            scheme = "socks5"
        if scheme not in {"http", "https", "socks5", "socks4"} or not parsed.netloc:
            logger.warning("浏览器忽略不支持的代理：%s=%s", name, value)
            continue
        return urlunsplit((scheme, parsed.netloc, parsed.path, parsed.query, parsed.fragment))
    return None


def find_browser_executable() -> str | None:
    """按显式配置、PATH 和常见安装位置的顺序寻找浏览器可执行文件。"""
    configured = str(getattr(settings, "chrome_path", "") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate)
        logger.warning("配置的浏览器路径不存在：%s", configured)

    for name in _BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return found

    project_chrome = PROJECT_ROOT / ".deps" / "chrome"
    candidates = [
        project_chrome,
        Path("/usr/bin/google-chrome"),
        Path("/usr/bin/google-chrome-stable"),
        Path("/usr/bin/chromium"),
        Path("/usr/bin/chromium-browser"),
        Path("/snap/bin/chromium"),
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)"))
        / "Microsoft/Edge/Application/msedge.exe",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def playwright_launch_kwargs() -> dict:
    """构造 Chromium 启动参数，并按需附加系统浏览器路径和代理。

    此处不启动浏览器；实际启动错误由调用方捕获处理。参数中的默认值适用于
    采集和搜索共用场景，调用方可在启动后另行配置浏览器上下文。
    """
    kwargs: dict = {
        "headless": True,
        "ignore_default_args": ["--enable-automation"],
        "args": [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-blink-features=AutomationControlled",
            "--lang=zh-CN",
        ],
    }
    executable = find_browser_executable()
    if executable:
        kwargs["executable_path"] = executable
    proxy = browser_proxy()
    if proxy:
        kwargs["proxy"] = {"server": proxy}
    return kwargs


def _block_heavy_route(route) -> None:
    """拦截图片/媒体/字体，减少 Google 会话与动态采集的流量和等待。"""
    try:
        if route.request.resource_type in _BLOCKED_RESOURCE_TYPES:
            route.abort()
        else:
            route.continue_()
    except Exception:  # noqa: BLE001 - 页面关闭时路由可能已失效
        pass
