"""系统默认播放器降级后端。

该后端只负责把公开媒体页面交给系统关联应用，不伪装成可控播放器。
因此不提供进度、倍速、线路切换和自动连播能力。
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys

logger = logging.getLogger(__name__)


class SystemDefaultPlayer:
    """将 URL 交给操作系统关联程序；不拥有外部进程或播放状态。"""

    supports_controls = False

    def __init__(self) -> None:
        self.wid: int | None = None
        self._opened = False

    def start(self, url: str, start_time: float = 0.0,
              use_ytdl: bool = False) -> bool:
        """按操作系统调用默认打开方式；start_time/use_ytdl 不被系统接口使用。"""
        self.stop()
        try:
            if sys.platform == "win32":
                os.startfile(url)  # type: ignore[attr-defined]
            elif sys.platform.startswith("linux"):
                subprocess.Popen(["xdg-open", url], close_fds=True)
            else:
                raise RuntimeError(f"暂不支持的系统：{sys.platform}")
            self._opened = True
            logger.info("媒体页面已交给系统默认应用打开")
            return True
        except Exception:
            logger.exception("调用系统默认播放器失败")
            self._opened = False
            return False

    def load_url(self, url: str, start_time: float = 0.0,
                 use_ytdl: bool = False) -> None:
        if not self.start(url, start_time, use_ytdl):
            raise RuntimeError("系统默认应用打开失败")

    def stop(self) -> None:
        """只清除本对象的打开标记，不终止由操作系统或用户管理的应用。"""
        # 外部进程属于操作系统/用户，不擅自终止。
        self._opened = False

    quit = stop

    @property
    def is_running(self) -> bool:
        return False

    @property
    def time_pos(self) -> float:
        return 0.0

    @property
    def duration(self) -> float:
        return 0.0

    @property
    def paused(self) -> bool:
        return False

    @property
    def volume(self) -> int:
        return 0

    @property
    def speed(self) -> float:
        return 1.0

    @property
    def ended(self) -> bool:
        return False

    @property
    def muted(self) -> bool:
        return False

    def pause(self) -> None: pass
    def resume(self) -> None: pass
    def toggle_pause(self) -> None: pass
    def seek(self, seconds: float, absolute: bool = True) -> None: pass
    def set_volume(self, volume: int) -> None: pass
    def set_speed(self, speed: float) -> None: pass
    def set_mute(self, muted: bool) -> None: pass
    def toggle_fullscreen(self) -> None: pass
    def get_tracks(self) -> list[dict]: return []
    def select_track(self, track_type: str, track_id: int | str | None) -> None: pass
