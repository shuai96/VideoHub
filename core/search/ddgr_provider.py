"""ddgr 搜索提供者（主力源）。

命令必须带 --noua（用户要求）：禁用自动更新 User-Agent，避免卡在 UA 更新请求。
"""
from __future__ import annotations

import json
import logging
import re
import shlex
import time
from typing import Any

from app.config import settings
from core.command import run_command
from core.models import Platform, ResultCategory, SearchResult

logger = logging.getLogger(__name__)

# 合集特征：通用模式，不针对任何具体剧目写死集数。
_COLLECTION_RE = re.compile(
    r"[全共]\s*\d{1,3}\s*集"
    r"|\d{1,3}\s*集全"
    r"|全集|合集|完整版"
    r"|完整第\s*[一二三四五六七八九十百\d]+\s*季"
    r"|第\s*[一二三四五六七八九十百\d]+\s*季\s*全"
    r"|播放列表|播单|playlist|season\s*\d+",
    re.I,
)


class DDGRUnavailableError(RuntimeError):
    """ddgr 未安装、命令失败或其输出无法解析时使用的 Provider 异常。"""

    pass


def normalize_url(url: str) -> str:
    """归一化镜像页：央视 big5 gate 页转回主站真实视频页。"""
    m = re.match(r"https?://big5\.cctv\.com/gate/big5/(.+)", url)
    return f"https://{m.group(1)}" if m else url


def detect_platform(host: str) -> Platform:
    """按已知域名片段归类平台；当前检查基于传入主机字符串。"""
    mapping = {
        "bilibili.com": Platform.BILIBILI, "b23.tv": Platform.BILIBILI,
        "youtube.com": Platform.YOUTUBE, "youtu.be": Platform.YOUTUBE,
        "v.qq.com": Platform.TENCENT, "iqiyi.com": Platform.IQIYI,
        "youku.com": Platform.YOUKU, "mgtv.com": Platform.MGTV,
        "cctv.com": Platform.CCTV,
        "sogou.com": Platform.SOGOU, "baidu.com": Platform.BAIDU,
    }
    for domain, platform in mapping.items():
        if domain in host:
            return platform
    return Platform.OTHER


def classify_result(title: str, url: str, snippet: str = "") -> tuple[ResultCategory, Platform]:
    """结合站点域名、URL 路径和文字线索判断作品/视频/合集/资讯类别。

    此处只做搜索结果类型标记；最终是否可播放须由解析阶段验证。
    """
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    platform = detect_platform(host)
    text = f"{title} {snippet}"

    if any(d in host for d in ("themoviedb.org", "tvmao.com", "baike.baidu.com")):
        return ResultCategory.WORK, platform
    if "douban.com" in host and "/subject/" in url and "/discussion/" not in url:
        return ResultCategory.WORK, platform

    video_platform = platform in (
        Platform.BILIBILI, Platform.TENCENT, Platform.IQIYI,
        Platform.YOUTUBE, Platform.YOUKU, Platform.MGTV, Platform.CCTV,
    )
    # 央视网分集视频页（/VIDAxxx.shtml）是真实免费视频，yt-dlp 有 CCTV 提取器；
    # 不能按资讯排除。big5 镜像 gate 页归一化到主站路径。
    if platform == Platform.CCTV and re.search(r"/VIDA\w+\.shtml", url):
        return ResultCategory.RESOURCE, platform
    if video_platform and _COLLECTION_RE.search(text):
        return ResultCategory.COLLECTION, platform
    if video_platform:
        return ResultCategory.RESOURCE, platform
    return ResultCategory.INFO, platform


class DDGRProvider:
    """封装 ddgr 命令行 JSON 搜索、有限重试和结果分类。"""

    def __init__(self, ddgr_path: str | None = None, timeout: int | None = None,
                 max_results: int | None = None, extra_args: str | None = None) -> None:
        """从调用参数或全局配置初始化命令路径及搜索约束。"""
        self.ddgr_path = ddgr_path or settings.ddgr_path
        self.timeout = timeout or settings.search_timeout
        self.max_results = max_results or settings.search_max_results
        self.extra_args = extra_args if extra_args is not None else settings.ddgr_extra_args

    def _build_command(self, query: str) -> list[str]:
        """生成 ddgr 参数列表；extra_args 经 shlex 拆分而非 shell 执行。"""
        cmd = [self.ddgr_path, "--json", "--noua"]
        for arg in shlex.split(self.extra_args):
            if arg not in cmd:
                cmd.append(arg)
        cmd += ["-n", str(self.max_results), query]
        return cmd

    def search(self, query: str) -> list[SearchResult]:
        """调用 ddgr 并将其 JSON 数组映射为搜索结果；永久命令错误直接抛出。"""
        cmd = self._build_command(query)
        result = None
        for attempt in range(2):
            result = run_command(cmd, timeout=self.timeout, label="ddgr")
            if not result.error and result.returncode == 0:
                break
            # 命令不存在等永久错误不重试；超时/临时非零退出最多补偿一次。
            if result.error and "超时" not in result.error:
                raise DDGRUnavailableError(result.error)
            if attempt == 0:
                logger.warning("ddgr 请求失败，0.5 秒后重试：%s", result.error or result.returncode)
                time.sleep(0.5)
        if result is None or result.error:
            raise DDGRUnavailableError(result.error if result else "ddgr 未返回结果")
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()[:300]
            raise DDGRUnavailableError(f"ddgr 返回码 {result.returncode}：{detail}")
        results = self._parse_output(result.stdout)
        logger.info("ddgr 解析出 %d 条结果（耗时 %.2fs）", len(results), result.elapsed)
        return results

    def _parse_output(self, raw: str) -> list[SearchResult]:
        """从 stdout 中首个 JSON 数组起始位置解析结果，忽略缺 URL/标题条目。"""
        raw = raw.strip()
        start = raw.find("[")
        if start == -1:
            raise DDGRUnavailableError(f"ddgr 输出无 JSON：{raw[:200]}")
        try:
            data: list[dict[str, Any]] = json.loads(raw[start:])
        except json.JSONDecodeError as exc:
            raise DDGRUnavailableError(f"ddgr JSON 解析失败：{exc}") from exc

        results = []
        for item in data:
            url, title = item.get("url", ""), item.get("title", "")
            if not url or not title:
                continue
            url = normalize_url(url)
            snippet = item.get("abstract", "")
            category, platform = classify_result(title, url, snippet)
            results.append(SearchResult(
                title=title, url=url, snippet=snippet, source="ddgr",
                category=category, platform=platform, raw=item,
            ))
        return results
