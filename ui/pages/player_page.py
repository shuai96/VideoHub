"""视频播放页：视频区 + 右侧剧集列表 + 控制条（MPV 内核）。"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSlider, QVBoxLayout, QWidget,
)

from core.models import Episode, Work
from core.player.mpv_player import MpvPlayer
from ui.app_state import AppState

logger = logging.getLogger(__name__)


class _FullscreenVideoWindow(QWidget):
    """独立的视频全屏承载窗口，不改变应用主窗口状态。"""

    def __init__(self, page, parent=None) -> None:
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint)
        self.page = page
        self.setObjectName("fullscreen_video_window")
        self.setStyleSheet("background-color: #000000;")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.controls = QWidget()
        self.controls.setStyleSheet(
            "QWidget { background-color: #171820; color: #F4F4F7; }"
            "QPushButton { background-color: #292a36; border: 0; padding: 9px 14px; border-radius: 7px; }"
        )
        row = QHBoxLayout(self.controls)
        self.prev_button = QPushButton("上一集")
        self.play_button = QPushButton("暂停")
        self.next_button = QPushButton("下一集")
        self.exit_button = QPushButton("退出全屏")
        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.time_label = QLabel("00:00 / 00:00")
        self.prev_button.clicked.connect(page.play_prev)
        self.play_button.clicked.connect(page.toggle_pause)
        self.next_button.clicked.connect(page.play_next)
        self.exit_button.clicked.connect(page._exit_fullscreen)
        self.seek_slider.sliderMoved.connect(page._on_seek)
        for widget in (self.prev_button, self.play_button, self.next_button):
            row.addWidget(widget)
        row.addWidget(self.seek_slider, 1)
        row.addWidget(self.time_label)
        row.addWidget(self.exit_button)
        root.addWidget(self.controls)
        self.controls.hide()
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.controls.hide)
        self._last_mouse_pos = QCursor.pos()
        self._mouse_poll_timer = QTimer(self)
        self._mouse_poll_timer.setInterval(250)
        self._mouse_poll_timer.timeout.connect(self._poll_mouse)
        self._mouse_poll_timer.start()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Escape, Qt.Key_F11):
            self.page._exit_fullscreen()
            event.accept()
            return
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.page._exit_fullscreen()
        event.accept()

    def show_controls(self) -> None:
        self.controls.show()
        self._hide_timer.start(2800)

    def mouseMoveEvent(self, event) -> None:
        self.show_controls()
        super().mouseMoveEvent(event)

    def _poll_mouse(self) -> None:
        pos = QCursor.pos()
        if pos != self._last_mouse_pos and self.geometry().contains(pos):
            self.show_controls()
        self._last_mouse_pos = pos


class _VideoSurface(QWidget):
    """可接收双击及全屏退出快捷键的视频承载控件。"""

    def __init__(self, fullscreen_toggle, mouse_activity, parent=None) -> None:
        super().__init__(parent)
        self._fullscreen_toggle = fullscreen_toggle
        self._mouse_activity = mouse_activity
        self.fullscreen_active = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    def mouseDoubleClickEvent(self, event) -> None:
        self._fullscreen_toggle()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        self._mouse_activity()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.fullscreen_active and event.key() in (Qt.Key_Escape, Qt.Key_F11):
            self._fullscreen_toggle()
            event.accept()
            return
        super().keyPressEvent(event)


class PlayerPage(QWidget):
    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("player_page")
        self.state = state
        self.player = MpvPlayer()
        self._work: Work | None = None
        self._current: tuple[int, int] | None = None
        self._current_url: str | None = None
        self._fullscreen_window: _FullscreenVideoWindow | None = None
        self._fullscreen_shortcuts: list[QShortcut] = []
        self._fullscreen = False
        self._auto_advanced_current = False
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)
        self.state.work_changed.connect(self.set_work)
        self._build_ui()
        self._install_shortcuts()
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
        self.video_widget = _VideoSurface(self._toggle_fullscreen, self._show_fullscreen_controls)
        self.video_widget.setObjectName("video_widget")
        self.video_widget.setMinimumSize(640, 360)
        self.video_placeholder = QLabel("选择一集开始播放\n\n（MPV 内核 · 倍速 / 全屏 / 进度记忆）")
        self.video_placeholder.setObjectName("video_placeholder")
        self.video_placeholder.setAlignment(Qt.AlignCenter)
        self.video_layout = QVBoxLayout(self.video_widget)
        self.video_layout.setContentsMargins(0, 0, 0, 0)
        self.video_layout.addWidget(self.video_placeholder)
        # 保存视频控件原本所属的外层布局。退出全屏时必须恢复到这里，
        # 不能把 video_widget 加入它自己的 video_layout。
        self._video_host_layout = left
        left.addWidget(self.video_widget, stretch=1)

        controls = QHBoxLayout()
        self.prev_btn = QPushButton("⏮ 上一集")
        self.play_pause_btn = QPushButton("⏸ 暂停")
        self.next_btn = QPushButton("下一集 ⏭")
        self.speed_btn = QPushButton("1.0x")
        self.fullscreen_btn = QPushButton("全屏")
        self.stop_btn = QPushButton("停止")
        self.favorite_btn = QPushButton("☆ 收藏")
        self.retry_btn = QPushButton("重试播放")
        self.retry_btn.setObjectName("control_button")
        self.retry_btn.setVisible(False)
        self.retry_btn.clicked.connect(self._retry_current)
        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("card_subtitle")
        for b in (self.prev_btn, self.play_pause_btn, self.next_btn, self.speed_btn, self.fullscreen_btn, self.stop_btn, self.favorite_btn):
            b.setObjectName("control_button")
        self.prev_btn.clicked.connect(self.play_prev)
        self.play_pause_btn.clicked.connect(self.toggle_pause)
        self.next_btn.clicked.connect(self.play_next)
        self.speed_btn.clicked.connect(self._cycle_speed)
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        self.stop_btn.clicked.connect(self.stop_playback)
        self.favorite_btn.clicked.connect(self._toggle_favorite)
        controls.addWidget(self.prev_btn)
        controls.addWidget(self.play_pause_btn)
        controls.addWidget(self.next_btn)
        controls.addWidget(self.speed_btn)
        controls.addWidget(self.fullscreen_btn)
        controls.addStretch(1)
        controls.addWidget(self.time_label)
        left.addLayout(controls)

        extra = QHBoxLayout()
        extra.addWidget(self.stop_btn)
        extra.addWidget(self.favorite_btn)
        extra.addWidget(self.retry_btn)
        extra.addWidget(QLabel("音量"))
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setMaximumWidth(130)
        self.volume_slider.valueChanged.connect(self._on_volume_changed)
        extra.addWidget(self.volume_slider)
        extra.addWidget(QLabel("音轨"))
        self.audio_track_combo = QComboBox()
        self.audio_track_combo.setMinimumWidth(120)
        self.audio_track_combo.currentIndexChanged.connect(self._on_audio_track_changed)
        extra.addWidget(self.audio_track_combo)
        extra.addWidget(QLabel("字幕"))
        self.subtitle_track_combo = QComboBox()
        self.subtitle_track_combo.setMinimumWidth(140)
        self.subtitle_track_combo.currentIndexChanged.connect(self._on_subtitle_track_changed)
        extra.addWidget(self.subtitle_track_combo)
        self.auto_next_check = QCheckBox("自动连播")
        self.auto_next_check.setChecked(True)
        extra.addWidget(self.auto_next_check)
        extra.addStretch(1)
        left.addLayout(extra)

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
        if self._work and (work is None or work.title != self._work.title):
            if self.player.is_running:
                self._save_progress()
            self.stop_playback()
        self._work = work
        self.episode_list.clear()
        if not work:
            self._show_empty()
            return
        self.title_label.setText(f"播放 · {work.title}")
        self._refresh_favorite_state()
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

        if self._current and self.player.is_running:
            self._save_progress()
        if self._fullscreen:
            self._exit_fullscreen(restart=False)
        self._current = (season, number)
        self._auto_advanced_current = False
        self._current_url = resource.url
        self.video_placeholder.hide()
        from database import repository as repo
        episode_id = repo.get_episode_id(season, number, self._work.title)
        start_time = repo.load_progress(episode_id) if episode_id else 0.0

        self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
        self.player.wid = int(self.video_widget.winId())

        if self.player.start(resource.url, start_time=start_time, use_ytdl=True):
            self._progress_timer.start(1000)
            self.play_pause_btn.setText("⏸ 暂停")
            self.speed_btn.setText(f"{self.player.speed:g}x")
            self.volume_slider.blockSignals(True)
            self.volume_slider.setValue(self.player.volume)
            self.volume_slider.blockSignals(False)
            QTimer.singleShot(700, self._refresh_tracks)
            self.title_label.setText(f"正在播放 · {self._work.title} 第{number:02d}集")
            self._highlight(season, number)
        else:
            self._current_url = None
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
        if not self._work:
            return
        # 跳过没有可播放资源的集，避免点击“下一集”后停在空集。
        eps = [e for e in self._work.sorted_episodes() if e.is_playable]
        if not eps:
            return
        idx = next((i for i, e in enumerate(eps)
                    if (e.season, e.number) == self._current), -1)
        nxt = (idx + delta) if idx >= 0 else (0 if delta > 0 else len(eps) - 1)
        if 0 <= nxt < len(eps):
            self.play_episode(eps[nxt].season, eps[nxt].number)

    def _cycle_speed(self) -> None:
        speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
        nxt = next((s for s in speeds if s > self.player.speed + 0.01), speeds[0])
        self.player.set_speed(nxt)
        self.speed_btn.setText(f"{nxt:g}x")

    def _capture_playback_state(self) -> tuple[float, bool, float]:
        if not self.player.is_running:
            return 0.0, False, self.player.speed
        return self.player.time_pos, self.player.paused, self.player.speed

    def _restart_for_surface(self, start_time: float, paused: bool, speed: float) -> None:
        """MPV 的 --wid 在启动时绑定；视频窗口换父级后需重建嵌入会话。"""
        if not self._current_url:
            return
        self.player.stop()
        self.player.wid = int(self.video_widget.winId())
        if not self.player.start(self._current_url, start_time=start_time, use_ytdl=True):
            logger.error("切换全屏承载窗口后，MPV 重新嵌入失败")
            return
        self.player.set_speed(speed)
        if paused:
            self.player.pause()
        self.play_pause_btn.setText("▶ 播放" if paused else "⏸ 暂停")

    def _show_fullscreen_controls(self) -> None:
        if self._fullscreen_window:
            self._fullscreen_window.show_controls()

    def _toggle_fullscreen(self) -> None:
        if self._fullscreen:
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def _enter_fullscreen(self) -> None:
        if self._fullscreen:
            return
        pos, paused, speed = self._capture_playback_state()
        self.player.stop()
        self._fullscreen_window = _FullscreenVideoWindow(self)
        self._video_host_layout.removeWidget(self.video_widget)
        self.video_widget.setMinimumSize(1, 1)
        self.video_widget.setParent(self._fullscreen_window)
        self._fullscreen_window.layout().insertWidget(0, self.video_widget, 1)
        self.video_widget.show()
        self._fullscreen = True
        self.video_widget.fullscreen_active = True
        self.fullscreen_btn.setText("退出全屏")
        self._fullscreen_window.showFullScreen()
        self._fullscreen_window.activateWindow()
        for sequence in ("Escape", "F11", "F"):
            shortcut = QShortcut(QKeySequence(sequence), self._fullscreen_window)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self._exit_fullscreen)
            self._fullscreen_shortcuts.append(shortcut)
        self.video_widget.setFocus()
        self._fullscreen_window.show_controls()
        if self._current_url:
            self._restart_for_surface(pos, paused, speed)

    def _exit_fullscreen(self, restart: bool = True) -> None:
        if not self._fullscreen:
            return
        pos, paused, speed = self._capture_playback_state()
        self.player.stop()
        window = self._fullscreen_window
        self._fullscreen_window = None
        for shortcut in self._fullscreen_shortcuts:
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self._fullscreen_shortcuts.clear()
        if window:
            window.layout().removeWidget(self.video_widget)
        self.video_widget.setParent(self)
        self._video_host_layout.addWidget(self.video_widget, stretch=1)
        self.video_widget.setMinimumSize(640, 360)
        self.video_widget.show()
        self._fullscreen = False
        self.video_widget.fullscreen_active = False
        self.fullscreen_btn.setText("全屏")
        if window:
            window.close()
            window.deleteLater()
        if restart and self._current_url:
            self._restart_for_surface(pos, paused, speed)

    def _refresh_favorite_state(self) -> None:
        if not self._work:
            self.favorite_btn.setText("☆ 收藏")
            return
        try:
            from database import repository as repo
            self.favorite_btn.setText("★ 已收藏" if repo.is_favorite(self._work.title) else "☆ 收藏")
        except Exception:
            logger.exception("读取收藏状态失败")

    def _toggle_favorite(self) -> None:
        if not self._work:
            return
        try:
            from database import repository as repo
            current = repo.is_favorite(self._work.title)
            if repo.set_favorite(self._work.title, not current):
                self._refresh_favorite_state()
        except Exception:
            logger.exception("更新收藏状态失败")

    def _install_shortcuts(self) -> None:
        shortcuts = [
            ("Space", self.toggle_pause),
            ("Right", lambda: self._seek_relative(10)),
            ("Left", lambda: self._seek_relative(-10)),
            ("Up", lambda: self._change_volume(5)),
            ("Down", lambda: self._change_volume(-5)),
            ("F", self._toggle_fullscreen),
            ("Escape", self._exit_fullscreen),
        ]
        self._shortcuts = []
        for sequence, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _seek_relative(self, seconds: int) -> None:
        if self.player.is_running:
            self.player.seek(seconds, absolute=False)

    def _change_volume(self, delta: int) -> None:
        self.volume_slider.setValue(max(0, min(100, self.volume_slider.value() + delta)))

    def _on_volume_changed(self, value: int) -> None:
        if self.player.is_running:
            self.player.set_volume(value)

    def _refresh_tracks(self) -> None:
        if not self.player.is_running:
            return
        tracks = self.player.get_tracks()
        self.audio_track_combo.blockSignals(True)
        self.subtitle_track_combo.blockSignals(True)
        self.audio_track_combo.clear()
        self.subtitle_track_combo.clear()
        self.subtitle_track_combo.addItem("关闭字幕", "no")
        for track in tracks:
            if not isinstance(track, dict):
                continue
            kind = track.get("type")
            track_id = track.get("id")
            if track_id is None or kind not in ("audio", "sub"):
                continue
            label = track.get("title") or track.get("lang") or f"轨道 {track_id}"
            if track.get("codec"):
                label = f"{label} · {track['codec']}"
            if kind == "audio":
                self.audio_track_combo.addItem(label, track_id)
                if track.get("selected"):
                    self.audio_track_combo.setCurrentIndex(self.audio_track_combo.count() - 1)
            else:
                self.subtitle_track_combo.addItem(label, track_id)
                if track.get("selected"):
                    self.subtitle_track_combo.setCurrentIndex(self.subtitle_track_combo.count() - 1)
        self.audio_track_combo.blockSignals(False)
        self.subtitle_track_combo.blockSignals(False)
        self.audio_track_combo.setEnabled(self.audio_track_combo.count() > 0)
        self.subtitle_track_combo.setEnabled(self.subtitle_track_combo.count() > 1)

    def _on_audio_track_changed(self, index: int) -> None:
        if index >= 0 and self.player.is_running:
            track_id = self.audio_track_combo.itemData(index)
            if track_id is not None:
                self.player.select_track("aid", track_id)

    def _on_subtitle_track_changed(self, index: int) -> None:
        if index >= 0 and self.player.is_running:
            self.player.select_track("sid", self.subtitle_track_combo.itemData(index))

    def _on_seek(self, value: int) -> None:
        if self.player.is_running and self.player.duration > 0:
            self.player.seek(self.player.duration * value / 1000)

    @Slot(QListWidgetItem)
    def _on_episode_double_clicked(self, item: QListWidgetItem) -> None:
        self.play_episode(*item.data(Qt.UserRole))

    def _save_progress(self, position: float | None = None,
                       duration: float | None = None) -> None:
        if not self._current or not self._work:
            return
        if position is None:
            position = self.player.time_pos
        if duration is None:
            duration = self.player.duration
        try:
            from database import repository as repo
            episode_id = repo.get_episode_id(*self._current, self._work.title)
            if episode_id:
                repo.save_progress(episode_id, position, duration)
        except Exception:
            logger.exception("保存观看进度失败")

    def _update_progress(self) -> None:
        if not self.player.is_running:
            self._progress_timer.stop()
            if self._current_url:
                self.video_placeholder.setText("播放器进程已退出\\n请检查播放日志，或点击“重试播放”")
                self.video_placeholder.show()
                self.retry_btn.setVisible(True)
            return
        pos, dur = self.player.time_pos, self.player.duration
        if dur > 0:
            progress = int(pos / dur * 1000)
            self.seek_slider.setValue(progress)
            self.time_label.setText(f"{_fmt(pos)} / {_fmt(dur)}")
            if self._fullscreen_window:
                if not self._fullscreen_window.seek_slider.isSliderDown():
                    self._fullscreen_window.seek_slider.setValue(progress)
                self._fullscreen_window.time_label.setText(f"{_fmt(pos)} / {_fmt(dur)}")
                self._fullscreen_window.play_button.setText("播放" if self.player.paused else "暂停")
            if (self.auto_next_check.isChecked() and not self._auto_advanced_current
                    and pos >= dur - 1.5):
                self._auto_advanced_current = True
                self.play_next()
                return
        self._save_progress(pos, dur)

    def _retry_current(self) -> None:
        if not self._current_url:
            return
        start_time = 0.0
        if self._current and self._work:
            try:
                from database import repository as repo
                episode_id = repo.get_episode_id(*self._current, self._work.title)
                if episode_id:
                    start_time = repo.load_progress(episode_id)
            except Exception:
                logger.exception("读取断点续播进度失败")
        self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
        self.player.wid = int(self.video_widget.winId())
        if self.player.start(self._current_url, start_time=start_time, use_ytdl=True):
            self.retry_btn.setVisible(False)
            self.video_placeholder.hide()
            self._progress_timer.start(1000)
            self.player.set_volume(self.volume_slider.value())
            self.play_pause_btn.setText("⏸ 暂停")
            self.speed_btn.setText(f"{self.player.speed:g}x")
            self.title_label.setText(
                f"正在播放 · {self._work.title} 第{self._current[1]:02d}集"
                if self._work and self._current else "正在播放"
            )
            QTimer.singleShot(700, self._refresh_tracks)
            self._highlight(*self._current) if self._current else None
        else:
            self.video_placeholder.setText("重试失败\\n请更换资源或检查网络连接")
            self.video_placeholder.show()
            self.retry_btn.setVisible(True)

    def _show_empty(self) -> None:
        self.title_label.setText("视频播放")
        self.video_placeholder.show()
        self.retry_btn.setVisible(False)
        self.time_label.setText("00:00 / 00:00")
        self.seek_slider.setValue(0)
        self._current = None
        self._current_url = None
        self.favorite_btn.setText("☆ 收藏")

    def stop_playback(self) -> None:
        self._progress_timer.stop()
        if self.player.is_running and self._current:
            self._save_progress()
        if self._fullscreen:
            self._exit_fullscreen(restart=False)
        self.player.stop()
        self._current = None
        self._current_url = None
        self.play_pause_btn.setText("▶ 播放")
        self.title_label.setText(f"播放 · {self._work.title}" if self._work else "视频播放")
        self.retry_btn.setVisible(False)
        self.time_label.setText("00:00 / 00:00")
        self.seek_slider.setValue(0)
        self.video_placeholder.show()


def _fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"
