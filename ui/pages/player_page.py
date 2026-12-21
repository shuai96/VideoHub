"""视频播放页：视频区 + 右侧剧集列表 + 控制条（MPV 内核）。"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QSlider, QVBoxLayout, QWidget,
)

from core.models import Episode, Work
from core.player.mpv_player import MpvPlayer
from ui.app_state import AppState

logger = logging.getLogger(__name__)


class PlayerPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("player_page")
        self.state = state
        self.player = MpvPlayer()
        self._work: Work | None = None
        self._current: tuple[int, int] | None = None
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)
        self.state.work_changed.connect(self.set_work)
        self._build_ui()
        self._show_empty()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        self.title_label = QLabel("视频播放")
        self.title_label.setObjectName("page_title")
        root.addWidget(self.title_label)

        body = QHBoxLayout()
        body.setSpacing(16)

        left = QVBoxLayout()
        self.video_widget = QWidget()
        self.video_widget.setObjectName("video_widget")
        self.video_widget.setMinimumSize(640, 360)
        # Delay native-window creation until playback starts. Creating an
        # # embedded MPV surface while this stacked page is hidden can steal
        # mouse input from other pages on some Linux window systems.
        self.video_placeholder = QLabel("选择一集开始播放\n\n（MPV 内核 · 倍速 / 全屏 / 进度记忆）")
        self.video_placeholder.setObjectName("video_placeholder")
        self.video_placeholder.setAlignment(Qt.AlignCenter)
        self.video_placeholder.setParent(self.video_widget)
        left.addWidget(self.video_widget, stretch=1)

        controls = QHBoxLayout()
        self.prev_btn = QPushButton("⏮ 上一集")
        self.play_pause_btn = QPushButton("⏸ 暂停")
        self.next_btn = QPushButton("下一集 ⏭")
        self.speed_btn = QPushButton("1.0x")
        self.fullscreen_btn = QPushButton("全屏")
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("card_subtitle")
        for b in (self.prev_btn, self.play_pause_btn, self.next_btn, self.speed_btn, self.fullscreen_btn):
            b.setObjectName("control_button")
        self.prev_btn.clicked.connect(self.play_prev)
        self.play_pause_btn.clicked.connect(self.toggle_pause)
        self.next_btn.clicked.connect(self.play_next)
        self.speed_btn.clicked.connect(self._cycle_speed)
        self.fullscreen_btn.clicked.connect(self.player.toggle_fullscreen)
        controls.addWidget(self.prev_btn)
        controls.addWidget(self.play_pause_btn)
        controls.addWidget(self.next_btn)
        controls.addWidget(self.speed_btn)
        controls.addWidget(self.fullscreen_btn)
        controls.addStretch(1)
        controls.addWidget(self.time_label)
        left.addLayout(controls)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderMoved.connect(self._on_seek)
        left.addWidget(self.seek_slider)
        body.addLayout(left, stretch=3)

        right = QVBoxLayout()
        right.addWidget(QLabel("剧集列表"))
        self.episode_list = QListWidget()
        self.episode_list.itemDoubleClicked.connect(self._on_episode_double_clicked)
        right.addWidget(self.episode_list)
        body.addLayout(right, stretch=1)
        root.addLayout(body)

    def set_work(self, work: Work | None) -> None:
        self._work = work
        self.episode_list.clear()
        if not work:
            self._show_empty()
            return
        self.title_label.setText(f"播放 · {work.title}")
        for ep in work.sorted_episodes():
            item = QListWidgetItem(f"S{ep.season}E{ep.number:02d}  {ep.title}")
            item.setData(Qt.UserRole, (ep.season, ep.number))
            if not ep.is_playable:
                item.setText(item.text() + "  [无资源]")
            self.episode_list.addItem(item)

    def play_episode(self, season: int, number: int) -> None:
        if not self._work:
            return
        ep: Episode | None = self._work.episodes.get((season, number))
        if not ep or not ep.is_playable:
            logger.warning("第%d集无可播放资源", number)
            return
        resource = next((r for r in ep.resources if r.playable), None)
        if not resource:
            logger.warning("第%d集没有可交给 MPV 解析的资源", number)
            return

        self._current = (season, number)
        self.video_placeholder.hide()
        from database import repository as repo
        episode_id = repo.get_episode_id(season, number)
        start_time = repo.load_progress(episode_id) if episode_id else 0.0

        # mpv --wid embeds into X11/Win32 windows, but a Qt Wayland
        # surface is not a valid X11 window ID. On Wayland, let MPV open its
        # own window; on X11, embed it in this widget.
        import os
        is_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) and (
            os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        )
        if is_wayland:
            self.player.wid = None
            self.video_placeholder.setText(
                "正在启动 MPV 独立播放窗口…\\n"
                "Wayland 环境下使用独立窗口播放"
            )
        else:
            self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
            self.player.wid = int(self.video_widget.winId())

        if self.player.start(resource.url, start_time=start_time, use_ytdl=True):
            self._progress_timer.start(1000)
            self.play_pause_btn.setText("⏸ 暂停")
            self.title_label.setText(f"正在播放 · {self._work.title} 第{number:02d}集")
            self._highlight(season, number)
        else:
            self.video_placeholder.setText("MPV 启动失败\n请检查 mpv 是否安装、播放地址是否有效")
            self.video_placeholder.show()

    def _highlight(self, season: int, number: int) -> None:
        for i in range(self.episode_list.count()):
            item = self.episode_list.item(i)
            if item.data(Qt.UserRole) == (season, number):
                self.episode_list.setCurrentItem(item)
                break

    def toggle_pause(self) -> None:
        if not self.player.is_running:
            return
        self.player.toggle_pause()
        self.play_pause_btn.setText("▶ 播放" if self.player.paused else "⏸ 暂停")

    def play_next(self) -> None:
        self._step(1)

    def play_prev(self) -> None:
        self._step(-1)

    def _step(self, delta: int) -> None:
        if not self._work or not self._current:
            return
        eps = self._work.sorted_episodes()
        idx = next((i for i, e in enumerate(eps)
                    if (e.season, e.number) == self._current), -1)
        nxt = idx + delta
        if 0 <= nxt < len(eps):
            self.play_episode(eps[nxt].season, eps[nxt].number)

    def _cycle_speed(self) -> None:
        speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
        nxt = next((s for s in speeds if s > self.player.speed + 0.01), speeds[0])
        self.player.set_speed(nxt)
        self.speed_btn.setText(f"{nxt:g}x")

    def _on_seek(self, value: int) -> None:
        if self.player.is_running and self.player.duration > 0:
            self.player.seek(self.player.duration * value / 1000)

    @Slot(QListWidgetItem)
    def _on_episode_double_clicked(self, item: QListWidgetItem) -> None:
        self.play_episode(*item.data(Qt.UserRole))

    def _update_progress(self) -> None:
        if not self.player.is_running:
            self._progress_timer.stop()
            return
        pos, dur = self.player.time_pos, self.player.duration
        if dur > 0:
            self.seek_slider.setValue(int(pos / dur * 1000))
            self.time_label.setText(f"{_fmt(pos)} / {_fmt(dur)}")
        if self._current:
            from database import repository as repo
            episode_id = repo.get_episode_id(*self._current)
            if episode_id:
                repo.save_progress(episode_id, pos, dur)

    def _show_empty(self) -> None:
        self.title_label.setText("视频播放")
        self.video_placeholder.show()
        self.time_label.setText("00:00 / 00:00")
        self.seek_slider.setValue(0)
        self._current = None

    def stop_playback(self) -> None:
        self._progress_timer.stop()
        self.player.stop()


def _fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"
