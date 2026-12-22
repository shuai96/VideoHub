"""按系统能力选择播放器，保持业务层不依赖平台判断。"""
from __future__ import annotations

import logging
import sys

from core.player.libmpv_player import LibMpvPlayer
from core.player.mpv_player import MpvPlayer
from core.player.system_player import SystemDefaultPlayer

logger = logging.getLogger(__name__)


def create_player():
    """优先 libmpv；Linux 保留现有 MPV IPC 后备；最后使用系统默认应用。"""
    try:
        import mpv  # noqa: F401 - 触发 Python 绑定与本机 libmpv 的加载检测
        player = LibMpvPlayer()
        logger.info("播放器后端选择：libmpv")
        return player
    except Exception as exc:
        logger.warning("libmpv 不可用：%s", exc)

    if sys.platform.startswith("linux"):
        logger.info("播放器后端选择：MPV CLI / IPC")
        return MpvPlayer()

    logger.warning("当前系统无可用嵌入式 MPV，降级为系统默认播放器")
    return SystemDefaultPlayer()
