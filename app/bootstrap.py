"""应用启动引导：配置日志并初始化数据库。

命令行入口和桌面界面都可调用 ``bootstrap``。调用顺序固定为先应用
命令行覆盖并配置日志，再初始化数据库，最后记录启动完成信息；日志
处理器只在首次配置时安装，后续调用可更新 root logger 的级别。
"""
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
    """把字符串/数字级别解析为 logging 常量，非法值回退 INFO。

    未显式传入级别时读取集中配置中的 ``settings.log_level``；字符串
    会去除首尾空白并转为大写，再查找本模块支持的别名映射。
    """
    if level is None:
        level = settings.log_level
    if isinstance(level, int):
        return level
    return _LEVELS.get(str(level).strip().upper(), logging.INFO)


def setup_logging(level: str | int | None = None) -> logging.Logger:
    """设置 root logger 级别并按需安装控制台、文件 handler。

    带有本模块标记的 handler 用于避免重复安装；控制台 handler 跟随
    root 级别，文件 handler（若启用且可打开）使用独立配置的级别。
    文件不可创建时忽略该 ``OSError``，不影响控制台日志。
    """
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
    """运行时切换 root logger 级别并同步配置值，返回生效级别。"""
    resolved = resolve_level(level)
    logging.getLogger().setLevel(resolved)
    settings.log_level = logging.getLevelName(resolved)
    logging.getLogger(__name__).info("日志级别切换为 %s", settings.log_level)
    return resolved


def current_level_name() -> str:
    """返回 root logger 当前级别对应的标准名称。"""
    return logging.getLevelName(logging.getLogger().level)


def init_database() -> None:
    """延迟导入数据库模型初始化函数并创建/准备数据库结构。"""
    from database.models import init_db
    init_db()


def bootstrap(log_level: str | int | None = None,
              log_commands: bool | None = None) -> None:
    """执行公共启动步骤；非 ``None`` 的 CLI 参数覆盖相应配置项。"""
    if log_commands is not None:
        settings.log_commands = log_commands
    # 日志先就绪，使数据库初始化阶段及其后的启动信息都能被记录。
    setup_logging(log_level)
    init_database()
    logging.getLogger(__name__).info(
        "VideoSearch 启动完成（日志级别=%s，命令日志=%s）",
        current_level_name(), "开" if settings.log_commands else "关",
    )