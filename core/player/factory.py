"""按平台和运行时能力选择播放器后端，并提供逐级降级。"""
from __future__ import annotations

import logging
import sys
from typing import Any

from core.player.libmpv_player import LibMpvPlayer
from core.player.mpv_player import MpvPlayer
from core.player.system_player import SystemDefaultPlayer
from core.player.vlc_player import VLCPlayer

logger = logging.getLogger(__name__)


class PlayerChain:
    """尝试嵌入式播放器；失败后降级，不把外部播放器伪装成可控内核。"""

    def __init__(self, backends: list[Any]) -> None:
        self._backends = backends
        self._active: Any | None = None
        self._wid: int | None = None

    @property
    def wid(self) -> int | None:
        return self._wid

    @wid.setter
    def wid(self, value: int | None) -> None:
        self._wid = value
        for backend in self._backends:
            if hasattr(backend, "wid"):
                backend.wid = value

    @property
    def supports_controls(self) -> bool:
        return bool(self._active and getattr(self._active, "supports_controls", False))

    @property
    def is_running(self) -> bool:
        return bool(self._active and self._active.is_running)

    def start(self, url: str, start_time: float = 0.0, use_ytdl: bool = False) -> bool:
        self.stop()
        for backend in self._backends:
            try:
                backend.wid = self._wid if hasattr(backend, "wid") else None
                if backend.start(url, start_time=start_time, use_ytdl=use_ytdl):
                    self._active = backend
                    logger.info("播放器后端启动成功：%s", type(backend).__name__)
                    return True
            except Exception:
                logger.exception("播放器后端启动异常：%s", type(backend).__name__)
        self._active = None
        logger.error("所有播放器后端均启动失败")
        return False

    def _call(self, method: str, *args, **kwargs):
        if self._active is None:
            return None
        return getattr(self._active, method)(*args, **kwargs)

    def load_url(self, *args, **kwargs): return self._call("load_url", *args, **kwargs)
    def stop(self) -> None:
        if self._active is not None:
            self._active.stop()
        self._active = None
    quit = stop
    def pause(self): return self._call("pause")
    def resume(self): return self._call("resume")
    def toggle_pause(self): return self._call("toggle_pause")
    def seek(self, *args, **kwargs): return self._call("seek", *args, **kwargs)
    def set_volume(self, *args, **kwargs): return self._call("set_volume", *args, **kwargs)
    def set_speed(self, *args, **kwargs): return self._call("set_speed", *args, **kwargs)
    def get_tracks(self): return self._call("get_tracks") or []
    def select_track(self, *args, **kwargs): return self._call("select_track", *args, **kwargs)
    def set_mute(self, *args, **kwargs): return self._call("set_mute", *args, **kwargs)
    def toggle_fullscreen(self): return self._call("toggle_fullscreen")

    @property
    def time_pos(self): return float(getattr(self._active, "time_pos", 0.0) or 0.0)
    @property
    def duration(self): return float(getattr(self._active, "duration", 0.0) or 0.0)
    @property
    def paused(self): return bool(getattr(self._active, "paused", False))
    @property
    def volume(self): return int(getattr(self._active, "volume", 0) or 0)
    @property
    def speed(self): return float(getattr(self._active, "speed", 1.0) or 1.0)
    @property
    def ended(self): return bool(getattr(self._active, "ended", False))


def create_player() -> PlayerChain:
    """Windows: libmpv → libVLC → 系统默认；Linux: libmpv → libVLC → MPV IPC → 系统默认。"""
    backends: list[Any] = [LibMpvPlayer()]
    if sys.platform.startswith("linux"):
        # Wayland/XWayland 环境优先保留已有 MPV IPC 路径；libVLC 放在其后。
        backends.extend([MpvPlayer(), VLCPlayer()])
    else:
        backends.append(VLCPlayer())
    backends.append(SystemDefaultPlayer())
    logger.info("播放器候选后端：%s", ", ".join(type(item).__name__ for item in backends))
    return PlayerChain(backends)
