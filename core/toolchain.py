"""外部工具真实可用性探测。

不写死「服务就绪」：实际执行 --version 命令，把命令与结果记入日志，
UI 依据真实返回渲染状态。
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass

from app.config import settings
from core.command import run_command

logger = logging.getLogger(__name__)


@dataclass
class ToolStatus:
    """单个外部可执行工具的探测结果及面向界面的简短描述。"""

    name: str
    path: str
    available: bool
    detail: str = ""

    @property
    def label(self) -> str:
        """将探测状态格式化为简短中文标签。"""
        return f"{self.name} {'可用' if self.available else '不可用'}"


def probe_tool(name: str, path: str, version_args: list[str] | None = None,
               timeout: float = 10.0) -> ToolStatus:
    """从 PATH 定位并执行版本命令；缺失、超时或非零退出均记为不可用。"""
    resolved = shutil.which(path) or ""
    if not resolved:
        logger.warning("[%s] 未找到可执行文件：%s", name, path)
        return ToolStatus(name, path, False, f"未安装或不在 PATH：{path}")
    result = run_command([resolved] + (version_args or ["--version"]),
                         timeout=timeout, label=f"{name}-version")
    if result.error:
        return ToolStatus(name, resolved, False, result.error)
    if result.returncode != 0:
        return ToolStatus(name, resolved, False,
                          f"返回码 {result.returncode}：{(result.stderr or result.stdout)[:120]}")
    first = (result.stdout or result.stderr).strip().splitlines()
    return ToolStatus(name, resolved, True, first[0][:120] if first else "")


def probe_all() -> list[ToolStatus]:
    """探测搜索/解析/播放三条链路的真实状态。"""
    statuses = [
        probe_tool("ddgr", settings.ddgr_path),
        probe_tool("yt-dlp", settings.ytdlp_path),
        probe_tool("mpv", settings.mpv_path),
    ]
    logger.info("工具链探测结果：%s", " | ".join(
        f"{s.name}={'OK' if s.available else 'FAIL'}({s.detail})" for s in statuses))
    return statuses