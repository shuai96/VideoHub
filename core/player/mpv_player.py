"""MPV 播放内核：IPC socket 通信。

注意：headless 环境必须用 --vo=null --ao=null，否则 IPC 事件循环卡死。
IPC 读取用持久 buffer + recv，不能用 makefile()（会丢响应）。
"""
from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from app.config import settings
from core.command import log_ipc, spawn

logger = logging.getLogger(__name__)

_CONTROL_COMMANDS = {"loadfile", "seek", "set_property", "cycle", "quit", "playlist-clear"}


def _mpv_msg_level() -> str:
    """mpv 自身日志级别跟随应用日志开关。"""
    level = logging.getLogger().level
    if level <= logging.DEBUG:
        return "debug"
    if level <= logging.INFO:
        return "info"
    if level <= logging.WARNING:
        return "warn"
    return "error"


class MpvPlayer:
    # MPV CLI 通过 IPC 提供进度、暂停、音量、倍速、全屏等应用内控制。
    supports_controls = True

    def __init__(self, mpv_path: str | None = None, wid: int | None = None,
                 headless: bool | None = None) -> None:
        """准备 IPC 状态；headless 默认由 DISPLAY 是否存在决定。"""
        self.mpv_path = mpv_path or settings.mpv_path
        self.wid = wid
        self.headless = headless if headless is not None else not bool(os.environ.get("DISPLAY"))
        self.proc: subprocess.Popen | None = None
        self.socket_path: str | None = None
        self._sock: socket.socket | None = None
        self._request_id = 0
        self._buffer = ""
        self._volume = settings.default_volume
        self._speed = settings.default_speed

    @staticmethod
    def _input_url(url: str, use_ytdl: bool) -> str:
        """让 MPV 的 yt-dlp hook 解析网页，而不是要求调用方提供媒体直链。"""
        if use_ytdl and not url.startswith("ytdl://"):
            return f"ytdl://{url}"
        return url

    def start(self, url: str, start_time: float = 0.0,
              use_ytdl: bool = False) -> bool:
        """启动 mpv 并轮询 IPC socket 就绪状态，失败时回收进程与 socket。

        命令行参数依部署模式选择无头音视频输出或嵌入 X11 窗口；
        socket 创建后连接成功才算启动成功。
        """
        self.stop()
        self.socket_path = str(Path(tempfile.gettempdir()) / f"videosearch_mpv_{os.getpid()}.sock")
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)
        log_path = str(Path(tempfile.gettempdir()) / f"videohub-mpv-{os.getpid()}.log")
        cmd = [
            self.mpv_path, f"--input-ipc-server={self.socket_path}",
            "--force-window=yes", "--keep-open=yes", "--ytdl=yes",
            # 输入由 Qt 播放页处理，避免 MPV 在嵌入模式下抢走 Esc/F11 等按键。
            "--input-default-bindings=no", "--input-vo-keyboard=no",
            f"--log-file={log_path}", f"--msg-level=all={_mpv_msg_level()}",
            f"--volume={self._volume}", f"--speed={self._speed}", "--osd-level=1",
        ]
        if self.headless:
            cmd += ["--vo=null", "--ao=null"]
        if self.wid:
            cmd.append(f"--wid={self.wid}")
            # 嵌入必须走 X11。vo=x11 不依赖 GPU/EGL，在 Xwayland 下最稳；
            # 软件输出不支持 vaapi 硬解，显式关闭避免初始化失败。
            cmd += ["--vo=x11", "--hwdec=no"]
        if start_time > 0:
            cmd.append(f"--start={start_time}")
        cmd.append(self._input_url(url, use_ytdl))
        logger.info("MPV 详细日志：%s", log_path)
        self.proc = spawn(cmd, label="mpv")
        if self.proc is None:
            logger.error("mpv 启动失败：%s", self.mpv_path)
            self.socket_path = None
            return False
        for _ in range(50):
            if self.proc.poll() is not None:
                logger.error("mpv 在 IPC 就绪前退出，返回码：%s", self.proc.returncode)
                self.stop()
                return False
            if os.path.exists(self.socket_path):
                try:
                    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    sock.connect(self.socket_path)
                    self._sock = sock
                    logger.info("mpv IPC 已连接：%s", self.socket_path)
                    return True
                except OSError:
                    # Socket 文件可能先于 mpv 的 accept 端点就绪；短暂重试至上限。
                    if self._sock:
                        self._sock.close()
                        self._sock = None
            time.sleep(0.1)
        logger.error("mpv IPC 连接超时：%s", self.socket_path)
        self.stop()
        return False

    def stop(self) -> None:
        """关闭 IPC，先温和终止 mpv，超时后强制结束并清除临时 socket 状态。"""
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    logger.error("MPV 进程强制终止后仍未退出")
        self.proc = None
        if self.socket_path and os.path.exists(self.socket_path):
            try:
                os.unlink(self.socket_path)
            except OSError:
                pass
        self.socket_path = None
        self._buffer = ""

    @property
    def is_running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def ended(self) -> bool:
        """仅在 MPV 明确报告 EOF 时认为播放结束，避免缓冲触发自动连播。"""
        return bool(self.get_property("eof-reached"))

    def _command(self, *args: Any) -> dict[str, Any] | None:
        """发送带 request_id 的 JSON IPC 命令，并在短期限内匹配响应。

        MPV 可能在同一读取块内返回多行，因此保留未消费尾部到持久 buffer；
        忽略事件和其他请求响应，仅将本次 request_id 的消息交还调用方。
        """
        if not self._sock:
            return None
        level = logging.INFO if args and args[0] in _CONTROL_COMMANDS else logging.DEBUG
        self._request_id += 1
        rid = self._request_id
        payload = json.dumps({"command": list(args), "request_id": rid}) + "\n"
        try:
            self._sock.sendall(payload.encode("utf-8"))
            # UI 线程上的 IPC 查询必须快速失败，避免网络卡顿时冻结界面。
            self._sock.settimeout(0.35)
            deadline = time.time() + 0.35
            while time.time() < deadline:
                while "\n" in self._buffer:
                    line, self._buffer = self._buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if msg.get("request_id") == rid:
                        log_ipc("mpv", args, msg, level)
                        return msg
                chunk = self._sock.recv(65536).decode("utf-8", errors="replace")
                if not chunk:
                    break
                self._buffer += chunk
        except (OSError, socket.timeout) as exc:
            logger.warning("IPC 命令失败：%s → %s", list(args), exc)
        log_ipc("mpv", args, "无响应（超时或连接断开）", level)
        return None

    def get_property(self, name: str) -> Any:
        resp = self._command("get_property", name)
        return resp.get("data") if resp and resp.get("error") == "success" else None

    def get_tracks(self) -> list[dict[str, Any]]:
        """返回 MPV 当前音轨/字幕轨信息。"""
        tracks = self.get_property("track-list")
        return tracks if isinstance(tracks, list) else []

    def select_track(self, track_type: str, track_id: int | str | None) -> None:
        """切换音轨/字幕轨；字幕可传 'no' 关闭。"""
        if track_type not in ("aid", "sid"):
            raise ValueError("track_type must be 'aid' or 'sid'")
        self.set_property(track_type, track_id if track_id is not None else "no")

    def set_mute(self, muted: bool) -> None:
        self.set_property("mute", bool(muted))

    @property
    def muted(self) -> bool:
        return bool(self.get_property("mute"))

    def set_property(self, name: str, value: Any) -> None:
        self._command("set_property", name, value)

    def toggle_pause(self) -> None:
        self._command("cycle", "pause")

    def pause(self) -> None:
        self.set_property("pause", True)

    def resume(self) -> None:
        self.set_property("pause", False)

    @property
    def paused(self) -> bool:
        return bool(self.get_property("pause"))

    @property
    def time_pos(self) -> float:
        return float(self.get_property("time-pos") or 0.0)

    @property
    def duration(self) -> float:
        return float(self.get_property("duration") or 0.0)

    def seek(self, seconds: float, absolute: bool = True) -> None:
        self._command("seek", seconds, "absolute" if absolute else "relative")

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, volume))
        self.set_property("volume", self._volume)

    @property
    def volume(self) -> int:
        return int(self.get_property("volume") or self._volume)

    def set_speed(self, speed: float) -> None:
        self._speed = max(0.5, min(2.0, speed))
        self.set_property("speed", self._speed)

    @property
    def speed(self) -> float:
        return float(self.get_property("speed") or self._speed)

    def toggle_fullscreen(self) -> None:
        self._command("cycle", "fullscreen")

    def load_url(self, url: str, start_time: float = 0.0,
                 use_ytdl: bool = False) -> None:
        """有活动进程时替换播放列表中的媒体，否则重新启动后端。"""
        input_url = self._input_url(url, use_ytdl)
        if not self.is_running:
            self.start(url, start_time, use_ytdl=use_ytdl)
            return
        self._command("playlist-clear")
        self._command("loadfile", input_url, "replace")
        if start_time > 0:
            self.set_property("time-pos", start_time)

    def quit(self) -> None:
        if self._sock:
            self._command("quit")
            time.sleep(0.2)
        self.stop()
