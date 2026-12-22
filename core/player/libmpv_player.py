"""libmpv 后端：跨 Windows/Linux 的首选嵌入式播放适配器。

需要安装 python-mpv 绑定及系统/应用随附的 libmpv 动态库。
导入和动态库加载均延迟到播放器实例创建时，缺失时由工厂降级。
"""
from __future__ import annotations

import logging
import locale
import sys
from typing import Any

logger = logging.getLogger(__name__)


class LibMpvPlayer:
    """通过 python-mpv 绑定直接管理 libmpv 实例的播放器后端。"""

    supports_controls = True

    def __init__(self, wid: int | None = None) -> None:
        """初始化未启动状态，并保存首次启动时使用的控制参数默认值。"""
        self.wid = wid
        self._player: Any = None
        self._closed = True
        self._volume = 80
        self._speed = 1.0

    def start(self, url: str, start_time: float = 0.0,
              use_ytdl: bool = False) -> bool:
        """延迟导入绑定并创建实例；任一初始化/载入错误都会清理并返回 False。"""
        self.stop()
        try:
            import mpv

            # python-mpv 官方 PyQt 示例要求 Qt 初始化后将 LC_NUMERIC 设为 C，
            # 避免区域数字格式影响 libmpv 的数值解析。
            locale.setlocale(locale.LC_NUMERIC, "C")
            options: dict[str, Any] = {
                "ytdl": bool(use_ytdl),
                "keep_open": True,
                "input_default_bindings": False,
                "input_vo_keyboard": False,
                "osc": False,
                "volume": self._volume,
                "speed": self._speed,
            }
            if self.wid:
                options["wid"] = str(int(self.wid))
                if sys.platform.startswith("linux"):
                    # Ubuntu Wayland 下使用 XWayland X11 视频输出，与旧 IPC 后端保持一致。
                    options["vo"] = "x11"
                    options["hwdec"] = "no"
            self._player = mpv.MPV(**options)
            self._closed = False
            self.load_url(url, start_time=start_time, use_ytdl=use_ytdl)
            logger.info("libmpv 已启动并载入媒体")
            return True
        except Exception:
            logger.exception("libmpv 初始化或加载失败")
            self.stop()
            return False

    def load_url(self, url: str, start_time: float = 0.0,
                 use_ytdl: bool = False) -> None:
        """在已运行实例中替换当前媒体，并可在载入命令中附带起播位置。"""
        if not self._player or self._closed:
            raise RuntimeError("libmpv 尚未启动")
        # python-mpv 的 ytdl=True 会调用 yt-dlp hook；不需要手工拼接 ytdl://。
        if start_time > 0:
            self._player.command("loadfile", url, "replace", -1, f"start={start_time}")
        else:
            self._player.command("loadfile", url, "replace")

    def stop(self) -> None:
        """先清空本地活动状态，再尽力终止底层实例；可重复调用。"""
        player, self._player = self._player, None
        self._closed = True
        if player is not None:
            try:
                player.terminate()
            except Exception:
                logger.exception("释放 libmpv 实例失败")

    quit = stop

    @property
    def is_running(self) -> bool:
        return self._player is not None and not self._closed

    def _get(self, name: str, default: Any = None) -> Any:
        """安全读取属性：未运行或属性暂不可用时返回调用方提供的默认值。"""
        if not self.is_running:
            return default
        try:
            return getattr(self._player, name.replace("-", "_"))
        except (AttributeError, RuntimeError):
            return default

    def get_property(self, name: str) -> Any:
        return self._get(name)

    def set_property(self, name: str, value: Any) -> None:
        if self.is_running:
            setattr(self._player, name.replace("-", "_"), value)

    @property
    def ended(self) -> bool:
        return bool(self._get("eof-reached", False))

    @property
    def time_pos(self) -> float:
        return float(self._get("time-pos", 0.0) or 0.0)

    @property
    def duration(self) -> float:
        return float(self._get("duration", 0.0) or 0.0)

    @property
    def paused(self) -> bool:
        return bool(self._get("pause", False))

    @property
    def volume(self) -> int:
        return int(self._get("volume", self._volume) or 0)

    @property
    def speed(self) -> float:
        return float(self._get("speed", self._speed) or 1.0)

    @property
    def muted(self) -> bool:
        return bool(self._get("mute", False))

    def pause(self) -> None:
        self.set_property("pause", True)

    def resume(self) -> None:
        self.set_property("pause", False)

    def toggle_pause(self) -> None:
        self.set_property("pause", not self.paused)

    def seek(self, seconds: float, absolute: bool = True) -> None:
        if self.is_running:
            self._player.seek(seconds, "absolute" if absolute else "relative")

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, int(volume)))
        self.set_property("volume", self._volume)

    def set_speed(self, speed: float) -> None:
        self._speed = max(0.25, min(4.0, float(speed)))
        self.set_property("speed", self._speed)

    def set_mute(self, muted: bool) -> None:
        self.set_property("mute", bool(muted))

    def toggle_fullscreen(self) -> None:
        self.set_property("fullscreen", not bool(self._get("fullscreen", False)))

    def get_tracks(self) -> list[dict]:
        tracks = self._get("track-list", [])
        return tracks if isinstance(tracks, list) else []

    def select_track(self, track_type: str, track_id: int | str | None) -> None:
        if track_type not in {"aid", "sid"}:
            raise ValueError("track_type must be 'aid' or 'sid'")
        self.set_property(track_type, track_id)
