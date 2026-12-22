"""python-vlc / libVLC 播放器后端（可选依赖）。

需要系统安装 VLC 运行库，并安装 python-vlc。libVLC 的窗口句柄嵌入依赖
Qt 原生窗口；Linux 使用 X11 窗口句柄，Wayland 环境下由 XWayland 承载。
"""
from __future__ import annotations

import logging
import sys
from typing import Any

logger = logging.getLogger(__name__)


class VLCPlayer:
    """通过 python-vlc 控制 libVLC，提供音量、轨道和播放进度操作。"""

    supports_controls = True

    def __init__(self, wid: int | None = None) -> None:
        self.wid = wid
        self._instance: Any = None
        self._player: Any = None
        self._media: Any = None
        self._ended = False
        self._volume = 80
        self._speed = 1.0

    def start(self, url: str, start_time: float = 0.0,
              use_ytdl: bool = False) -> bool:
        """延迟加载可选依赖，创建实例并载入媒体；异常时释放已建资源。"""
        self.stop()
        try:
            import vlc
            self._instance = vlc.Instance("--no-video-title-show", "--quiet")
            if self._instance is None:
                raise RuntimeError("libVLC 实例创建失败")
            self._player = self._instance.media_player_new()
            self._player.audio_set_volume(self._volume)
            if self.wid:
                if sys.platform == "win32":
                    self._player.set_hwnd(int(self.wid))
                elif sys.platform.startswith("linux"):
                    self._player.set_xwindow(int(self.wid))
                elif sys.platform == "darwin":
                    self._player.set_nsobject(int(self.wid))
            manager = self._player.event_manager()
            manager.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_end)
            self.load_url(url, start_time=start_time, use_ytdl=use_ytdl)
            logger.info("libVLC 已启动并载入媒体")
            return True
        except Exception:
            logger.exception("libVLC 初始化或播放失败")
            self.stop()
            return False

    def _on_end(self, _event) -> None:
        """接收 libVLC 的播放结束事件并更新后端 EOF 标志。"""
        self._ended = True


    @staticmethod
    def _resolve_media_url(url: str) -> str:
        """通过 yt-dlp 解析公开页面媒体地址；不绕过 DRM/登录/付费访问控制。"""
        try:
            import yt_dlp
        except ImportError as exc:
            raise RuntimeError("VLC 播放网页资源需要安装 yt-dlp") from exc
        options = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "format": "best",
        }
        with yt_dlp.YoutubeDL(options) as extractor:
            info = extractor.extract_info(url, download=False)
        media_url = info.get("url") if isinstance(info, dict) else None
        if not media_url:
            raise RuntimeError("yt-dlp 未能解析出 VLC 可用的媒体地址")
        return str(media_url)

    def load_url(self, url: str, start_time: float = 0.0,
                 use_ytdl: bool = False) -> None:
        """创建并播放媒体；网页解析可选经 yt-dlp 完成，起播定位异步等待播放态。"""
        if self._player is None:
            raise RuntimeError("libVLC 尚未启动")
        self._ended = False
        media_url = self._resolve_media_url(url) if use_ytdl else url
        self._media = self._instance.media_new(media_url)
        self._player.set_media(self._media)
        result = self._player.play()
        if result == -1:
            raise RuntimeError("libVLC 无法开始播放媒体")
        if start_time > 0:
            # VLC 在媒体开始后才能 seek，短延迟由播放器内部异步完成。
            import threading
            def seek_when_ready():
                """等待播放器进入播放态后定位；实例被释放或重试耗尽时退出。"""
                import time
                for _ in range(30):
                    if self._player is None:
                        return
                    if self._player.is_playing():
                        self._player.set_time(int(start_time * 1000))
                        return
                    time.sleep(0.1)
            threading.Thread(target=seek_when_ready, daemon=True).start()

    def stop(self) -> None:
        """释放 media player、media 和 VLC instance，重复调用安全。"""
        player, self._player = self._player, None
        instance, self._instance = self._instance, None
        self._media = None
        if player is not None:
            try:
                player.stop()
                player.release()
            except Exception:
                logger.exception("释放 libVLC 播放器失败")
        if instance is not None:
            try:
                instance.release()
            except Exception:
                logger.exception("释放 libVLC 实例失败")

    quit = stop

    @property
    def is_running(self) -> bool:
        return self._player is not None

    @property
    def ended(self) -> bool:
        return self._ended

    @property
    def time_pos(self) -> float:
        return max(0, self._player.get_time() / 1000) if self._player else 0.0

    @property
    def duration(self) -> float:
        return max(0, self._player.get_length() / 1000) if self._player else 0.0

    @property
    def paused(self) -> bool:
        return bool(self._player and self._player.is_playing() == 0)

    @property
    def volume(self) -> int:
        return int(self._player.audio_get_volume()) if self._player else self._volume

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def muted(self) -> bool:
        return bool(self._player and self._player.audio_get_mute())

    def pause(self) -> None:
        if self._player: self._player.set_pause(1)

    def resume(self) -> None:
        if self._player: self._player.set_pause(0)

    def toggle_pause(self) -> None:
        if self._player: self._player.pause()

    def seek(self, seconds: float, absolute: bool = True) -> None:
        if self._player:
            target = seconds if absolute else self.time_pos + seconds
            self._player.set_time(max(0, int(target * 1000)))

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, int(volume)))
        if self._player: self._player.audio_set_volume(self._volume)

    def set_speed(self, speed: float) -> None:
        self._speed = max(0.25, min(4.0, float(speed)))
        if self._player and self._player.set_rate(self._speed) == -1:
            logger.warning("当前媒体或 VLC 模块不支持倍速 %.2f", self._speed)

    def set_mute(self, muted: bool) -> None:
        if self._player: self._player.audio_set_mute(bool(muted))

    def toggle_fullscreen(self) -> None:
        if self._player: self._player.toggle_fullscreen()

    def get_tracks(self) -> list[dict]:
        """合并可读取到的音轨和字幕轨描述；单类读取失败不影响另一类。"""
        if not self._player: return []
        tracks = []
        for kind, getter in (("aid", self._player.audio_get_track_description),
                             ("sid", self._player.video_get_spu_description)):
            try:
                tracks.extend({"type": kind, "id": item[0], "title": item[1]}
                              for item in (getter() or []))
            except Exception:
                logger.debug("读取 VLC 音轨失败", exc_info=True)
        return tracks

    def select_track(self, track_type: str, track_id: int | str | None) -> None:
        if not self._player: return
        if track_type == "aid":
            self._player.audio_set_track(int(track_id) if track_id is not None else -1)
        elif track_type == "sid":
            self._player.video_set_spu(int(track_id) if track_id is not None else -1)
        else:
            raise ValueError("track_type must be 'aid' or 'sid'")
