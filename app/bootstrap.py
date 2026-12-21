"""启动引导：日志 + 数据库初始化。"""
from __future__ import annotations

import logging
import sys

from .config import settings

_FMT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_DATE = "%Y-%m-%d %H:%M:%S"


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    root = logging.getLogger()
    if root.handlers:
        return root
    root.setLevel(level)
    fmt = logging.Formatter(_FMT, datefmt=_DATE)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)
    try:
        fh = logging.FileHandler(settings.data_dir / "videosearch.log", encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    return root


def init_database() -> None:
    from database.models import init_db
    init_db()


def bootstrap() -> None:
    setup_logging()
    init_database()
    logging.getLogger(__name__).info("VideoSearch 启动完成")
