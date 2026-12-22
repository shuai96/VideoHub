"""统一外部命令执行 + 全量日志。

所有 subprocess 调用都必须走这里，保证「每次执行的命令和结果」都被打印：
- INFO：完整命令行、返回码、耗时、输出摘要（截断长度可配）
- DEBUG：完整 stdout / stderr 原文
- 失败：WARNING/ERROR 级别输出 stderr

日志级别开关见 app.bootstrap.set_log_level / settings.log_level。
"""
from __future__ import annotations

import logging
import shlex
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Sequence

from app.config import settings

logger = logging.getLogger("videosearch.command")


def command_line(cmd: Sequence[str]) -> str:
    """用当前 shell 的转义规则格式化参数序列，供日志阅读和人工复现。"""
    return shlex.join([str(c) for c in cmd])


def _clip(text: str, limit: int) -> str:
    """裁剪 INFO 日志中的长文本；非正数限制表示不裁剪。"""
    text = (text or "").rstrip()
    if limit > 0 and len(text) > limit:
        return f"{text[:limit]}…[已截断，共 {len(text)} 字符，DEBUG 级别可见全文]"
    return text


@dataclass
class CommandResult:
    """外部命令执行结果；错误通过字段表达而不是要求调用方捕获异常。"""

    cmd: list[str]
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    elapsed: float = 0.0
    error: str = ""

    @property
    def ok(self) -> bool:
        """仅当命令正常返回码为零且没有执行错误时为真。"""
        return self.returncode == 0 and not self.error

    @property
    def line(self) -> str:
        """返回便于日志显示的完整命令行。"""
        return command_line(self.cmd)


def log_start(cmd: Sequence[str], label: str) -> None:
    """在命令日志开关启用时记录执行前的命令行。"""
    if settings.log_commands:
        logger.info("[%s] 执行命令：%s", label, command_line(cmd))


def log_output(label: str, stdout: str, stderr: str) -> None:
    """打印命令结果。INFO 给摘要，DEBUG 给全文。"""
    if not settings.log_commands:
        return
    limit = settings.log_output_limit
    if stdout:
        logger.info("[%s] stdout：%s", label, _clip(stdout, limit))
        logger.debug("[%s] stdout 全文：\n%s", label, stdout)
    if stderr:
        logger.info("[%s] stderr：%s", label, _clip(stderr, limit))
        logger.debug("[%s] stderr 全文：\n%s", label, stderr)


def run_command(cmd: Sequence[str], *, timeout: float, label: str,
                cwd: str | None = None) -> CommandResult:
    """同步执行命令，完整记录命令与结果。不抛异常，失败信息放在 result.error。"""
    argv = [str(c) for c in cmd]
    result = CommandResult(cmd=argv)
    log_start(argv, label)
    started = time.monotonic()
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="replace", cwd=cwd,
        )
    except FileNotFoundError:
        result.elapsed = time.monotonic() - started
        result.error = f"命令不存在：{argv[0]}"
        logger.error("[%s] %s（命令：%s）", label, result.error, command_line(argv))
        return result
    except subprocess.TimeoutExpired as exc:
        result.elapsed = time.monotonic() - started
        result.error = f"执行超时（{timeout}s）"
        result.stdout = _as_text(exc.stdout)
        result.stderr = _as_text(exc.stderr)
        logger.error("[%s] %s（命令：%s）", label, result.error, command_line(argv))
        log_output(label, result.stdout, result.stderr)
        return result
    except OSError as exc:
        result.elapsed = time.monotonic() - started
        result.error = f"执行失败：{exc}"
        logger.error("[%s] %s（命令：%s）", label, result.error, command_line(argv))
        return result

    result.elapsed = time.monotonic() - started
    result.returncode = proc.returncode
    result.stdout = proc.stdout or ""
    result.stderr = proc.stderr or ""
    level = logging.INFO if result.ok else logging.WARNING
    logger.log(level, "[%s] 结束：返回码=%s 耗时=%.2fs stdout=%d字符 stderr=%d字符",
               label, result.returncode, result.elapsed,
               len(result.stdout), len(result.stderr))
    log_output(label, result.stdout, result.stderr)
    return result


def spawn(cmd: Sequence[str], *, label: str) -> subprocess.Popen | None:
    """启动长驻进程（如 mpv）；启动失败返回 None，不接管后续进程生命周期。"""
    argv = [str(c) for c in cmd]
    log_start(argv, label)
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        logger.error("[%s] 命令不存在：%s", label, argv[0])
        return None
    except OSError as exc:
        logger.error("[%s] 启动失败：%s", label, exc)
        return None
    logger.info("[%s] 已启动 pid=%d", label, proc.pid)
    return proc


def log_ipc(label: str, command: Sequence[Any], response: Any,
            level: int = logging.DEBUG) -> None:
    """记录 MPV IPC 命令与响应。高频查询走 DEBUG，控制命令走 INFO。"""
    if not settings.log_commands:
        return
    logger.log(level, "[%s] IPC 命令：%s → 响应：%s", label,
               command_line([str(c) for c in command]),
               _clip(str(response), settings.log_output_limit))


def _as_text(value: Any) -> str:
    """将超时异常中的 bytes/string 输出统一转换为可记录的文本。"""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)