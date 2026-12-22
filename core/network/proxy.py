"""规范 HTTPX 使用的代理环境变量。

该模块只处理常见环境变量中 ``socks://`` 的协议别名，不替用户选择代理、
不验证代理连通性，也不改动 HTTP(S) 代理配置。
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

_PROXY_VARIABLES = (
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "all_proxy",
)


def normalize_proxy_environment() -> None:
    """Translate the common `socks://` alias to HTTPX's `socks5://` scheme.

    HTTPX supports SOCKS proxies through its socks extra and expects an explicit
    socks5:// URL. Some desktop proxy clients export socks:// instead.
    """
    for name in _PROXY_VARIABLES:
        value = os.environ.get(name)
        if not value:
            continue
        try:
            parsed = urlsplit(value)
        except ValueError:
            logger.warning("忽略格式错误的代理环境变量：%s", name)
            continue
        if parsed.scheme.lower() != "socks":
            continue
        normalized = urlunsplit(("socks5", parsed.netloc, parsed.path, parsed.query, parsed.fragment))
        os.environ[name] = normalized
        logger.info("代理协议已规范化：%s socks:// -> socks5://", name)
