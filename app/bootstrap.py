"""启动引导：日志（含级别开关）+ 数据库初始化。"""
from __future__ import annotations

import logging
import sys

from .config import settings

_FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATE = "%Y-%m-%d %H:%M:%S"

_LEVELS = {
    "DEBUG": logging.DEBUG, "INFO": logging.INFO,
    "WARNING": logging.WARNING, "WARN": logging.WARNING,
    "ERROR": logging.ERROR, "CRITICAL": logging.CRITICAL,
    "VERBOSE": logging.DEBUG, "QUIET": logging.WARNING,
}

LOG_LEVEL_CHOICES = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


def resolve_level(level: str | int | None) -> int:
    """把字符串/数字级别解析为 logging 常量，非法值回退 INFO。"""
    if level is None:
        level = settings.log_level
    if isinstance(level, int):
        return level
    return _LEVELS.get(str(level).strip().upper(), logging.INFO)


def setup_logging(level: str | int | None = None) -> logging.Logger:
    """安装 handler（幂等）并设置级别。可重复调用以切换级别。"""
    root = logging.getLogger()
    resolved = resolve_level(level)
    root.setLevel(resolved)
    fmt = logging.Formatter(_FMT, datefmt=_DATE)

    if not any(getattr(h, "_videosearch", False) for h in root.handlers):
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        console.setLevel(logging.NOTSET)  # 跟随 root，即级别开关
        console._videosearch = True       # type: ignore[attr-defined]
        root.addHandler(console)

        if settings.log_file_enabled:
            try:
                fh = logging.FileHandler(
                    settings.data_dir / "videosearch.log", encoding="utf-8"
                )
                fh.setFormatter(fmt)
                fh.setLevel(resolve_level(settings.log_file_level))
                fh._videosearch = True    # type: ignore[attr-defined]
                root.addHandler(fh)
            except OSError:
                pass

    logging.getLogger(__name__).debug("日志级别已设为 %s", logging.getLevelName(resolved))
    return root


def set_log_level(level: str | int) -> int:
    """运行时切换日志级别（设置页 / 代码内热切换），返回生效级别。"""
    resolved = resolve_level(level)
    logging.getLogger().setLevel(resolved)
    settings.log_level = logging.getLevelName(resolved)
    logging.getLogger(__name__).info("日志级别切换为 %s", settings.log_level)
    return resolved


def current_level_name() -> str:
    return logging.getLevelName(logging.getLogger().level)


def init_database() -> None:
    from database.models import init_db
    init_db()


def bootstrap(log_level: str | int | None = None,
              log_commands: bool | None = None) -> None:
    if log_commands is not None:
        settings.log_commands = log_commands
    setup_logging(log_level)
    init_database()
    logging.getLogger(__name__).info(
        "VideoSearch 启动完成（日志级别=%s，命令日志=%s）",
        current_level_name(), "开" if settings.log_commands else "关",
    )