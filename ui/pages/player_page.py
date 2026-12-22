"""视频播放页：视频区 + 右侧剧集列表 + 控制条（MPV 内核）。"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSlider, QVBoxLayout, QWidget,
)

from core.models import Episode, Work
from core.player.factory import create_player
from ui.app_state import AppState

logger = logging.getLogger(__name__)


class _VideoSurface(QWidget):
    """可接收双击及全屏退出快捷键的视频承载控件。"""

    def __init__(self, fullscreen_toggle, mouse_activity, parent=None) -> None:
        """保存全屏及鼠标活动回调，并启用键盘焦点和鼠标跟踪。"""
        super().__init__(parent)
        self._fullscreen_toggle = fullscreen_toggle
        self._mouse_activity = mouse_activity
        self.fullscreen_active = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    def mouseDoubleClickEvent(self, event) -> None:
        """双击切换全屏并标记鼠标事件已处理。"""
        self._fullscreen_toggle()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        """鼠标移动时通知播放器页面，并继续执行 QWidget 默认处理。"""
        self._mouse_activity()
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:
        """全屏状态下以 Escape/F11 退出全屏，其余按键交由基类处理。"""
        if self.fullscreen_active and event.key() in (Qt.Key_Escape, Qt.Key_F11):
            self._fullscreen_toggle()
            event.accept()
            return
        super().keyPressEvent(event)


class PlayerPage(QWidget):
    """MPV 播放器页面，管理视频控件、播放控制和本地观看进度。"""

    def __init__(self, state: AppState, parent=None) -> None:
        """创建播放器后端及播放状态，连接共享作品信号并建立界面。"""
        super().__init__(parent)
        self.setObjectName("player_page")
        self.state = state
        self.player = create_player()
        self._work: Work | None = None
        self._current: tuple[int, int] | None = None
        self._current_url: str | None = None
        self._current_resources = []
        self._fullscreen = False
        self._auto_advanced_current = False
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._update_progress)
        self.state.work_changed.connect(self.set_work)
        self._build_ui()
        self._install_shortcuts()
        self._show_empty()

    def _build_ui(self) -> None:
        """构建视频表面、播放/线路/音轨控制和剧集侧栏。"""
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
        self.resource_combo = QComboBox()
        self.resource_combo.setMinimumWidth(180)
        self.resource_combo.setPlaceholderText("选择播放线路")
        self.resource_combo.currentIndexChanged.connect(self._on_resource_changed)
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
        controls.addWidget(self.resource_combo)
        controls.addWidget(self.fullscreen_btn)
        controls.addStretch(1)
        controls.addWidget(self.time_label)
        left.addLayout(controls)

        self.extra_controls_widget = QWidget()
        extra = QHBoxLayout(self.extra_controls_widget)
        extra.setContentsMargins(0, 0, 0, 0)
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
        left.addWidget(self.extra_controls_widget)

        self.seek_slider = QSlider(Qt.Horizontal)
        self.seek_slider.setRange(0, 1000)
        self.seek_slider.sliderMoved.connect(self._on_seek)
        left.addWidget(self.seek_slider)
        body.addLayout(left, stretch=3)

        self.episode_panel = QWidget()
        right = QVBoxLayout(self.episode_panel)
        right.addWidget(QLabel("剧集列表"))
        self.episode_list = QListWidget()
        self.episode_list.itemDoubleClicked.connect(self._on_episode_double_clicked)
        right.addWidget(self.episode_list)
        body.addWidget(self.episode_panel, stretch=1)
        root.addLayout(body)

    def set_work(self, work: Work | None) -> None:
        """响应共享作品变化；切换作品时先保存进度并停止原播放。"""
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
        """选择目标剧集的首条可播放线路，恢复进度并启动或复用后端。

        外部播放器回退模式不会启用应用内控制；启动失败时保留重试提示。
        """
        if not self._work:
            return
        ep: Episode | None = self._work.episodes.get((season, number))
        if not ep or not ep.is_playable:
            logger.warning("第%d集无可播放资源", number)
            return
        resources = [r for r in ep.resources if r.playable]
        resource = resources[0] if resources else None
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
        self._current_resources = resources
        self.resource_combo.blockSignals(True)
        self.resource_combo.clear()
        for index, item in enumerate(resources, start=1):
            self.resource_combo.addItem(
                f"线路 {index} · {item.platform.label}", index - 1
            )
        self.resource_combo.setCurrentIndex(0)
        self.resource_combo.setEnabled(len(resources) > 1)
        self.resource_combo.blockSignals(False)
        self.video_placeholder.hide()
        from database import repository as repo
        episode_id = repo.get_episode_id(season, number, self._work.title)
        start_time = repo.load_progress(episode_id) if episode_id else 0.0

        self.video_widget.setAttribute(Qt.WA_NativeWindow, True)
        self.player.wid = int(self.video_widget.winId())

        if self.player.is_running:
            # 同一 MPV 进程内切换剧集，不通过 start() 触发 stop()/重启。
            self.player.load_url(resource.url, use_ytdl=True)
            if start_time > 0:
                QTimer.singleShot(1200, lambda pos=start_time: self.player.seek(pos))
            started = True
        else:
            started = self.player.start(resource.url, start_time=start_time, use_ytdl=True)

        if started:
            if not self.player.supports_controls:
                # 最终降级为系统默认应用时明确告知用户，不伪装为应用内播放器。
                self.video_placeholder.setText(
                    "已交给系统默认应用打开\n\n外部播放器不支持 VideoHub 内的进度、线路切换和自动连播。"
                )
                self.video_placeholder.show()
                self._set_controls_enabled(False)
                self._progress_timer.stop()
                return
            self._set_controls_enabled(True)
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

    def _set_controls_enabled(self, enabled: bool) -> None:
        """根据当前后端能力启停控件，避免外部播放器模式出现无效操作。"""
        for widget in (
            self.prev_btn, self.play_pause_btn, self.next_btn, self.speed_btn,
            self.resource_combo, self.fullscreen_btn, self.stop_btn,
            self.favorite_btn, self.volume_slider, self.audio_track_combo,
            self.subtitle_track_combo, self.auto_next_check, self.seek_slider,
        ):
            widget.setEnabled(enabled)

    def _on_resource_changed(self, index: int) -> None:
        """切换当前剧集线路并尽量恢复切换前的播放位置、暂停态和倍速。"""
        if index < 0 or index >= len(self._current_resources) or not self._current:
            return
        if not self.player.is_running:
            return
        resource = self._current_resources[index]
        if resource.url == self._current_url:
            return
        position = self.player.time_pos
        was_paused = self.player.paused
        speed = self.player.speed
        self._save_progress(position, self.player.duration)
        self._current_url = resource.url
        # 线路切换复用现有 MPV 进程，加载成功后恢复原播放位置。
        self.player.load_url(resource.url, use_ytdl=True)
        self.player.set_speed(speed)
        QTimer.singleShot(1200, lambda pos=position: self.player.seek(pos))
        if was_paused:
            QTimer.singleShot(1200, lambda: self.player.pause())

    def _highlight(self, season: int, number: int) -> None:
        """在侧栏中定位并选中指定季集对应的列表项。"""
        for i in range(self.episode_list.count()):
            item = self.episode_list.item(i)
            if item.data(Qt.UserRole) == (season, number):
                self.episode_list.setCurrentItem(item)
                break

    def toggle_pause(self) -> None:
        """切换后端暂停状态并更新按钮文案。"""
        if not self.player.is_running:
            return
        self.player.toggle_pause()
        self.play_pause_btn.setText("▶ 播放" if self.player.paused else "⏸ 暂停")

    def play_next(self) -> None:
        """请求播放排序后下一条可播放剧集。"""
        self._step(1)

    def play_prev(self) -> None:
        """请求播放排序后上一条可播放剧集。"""
        self._step(-1)

    def _step(self, delta: int) -> None:
        """按偏移量在可播放剧集序列中移动；越界时不循环跳转。"""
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
        """按预设速度序列切换后端倍速并更新按钮文字。"""
        speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
        nxt = next((s for s in speeds if s > self.player.speed + 0.01), speeds[0])
        self.player.set_speed(nxt)
        self.speed_btn.setText(f"{nxt:g}x")

    def _capture_playback_state(self) -> tuple[float, bool, float]:
        """读取后端的播放位置、暂停标志和速度；后端未运行时位置归零。"""
        if not self.player.is_running:
            return 0.0, False, self.player.speed
        return self.player.time_pos, self.player.paused, self.player.speed

    def _show_fullscreen_controls(self) -> None:
        # 控制条使用播放器页面原有控件，不创建独立窗口。
        return

    def _toggle_fullscreen(self) -> None:
        """根据当前全屏标志选择进入或退出全屏流程。"""
        if self._fullscreen:
            self._exit_fullscreen()
        else:
            self._enter_fullscreen()

    def _enter_fullscreen(self) -> None:
        """隐藏周边控件并请求主窗口全屏，不重建视频窗口或后端。"""
        if self._fullscreen or not self.player.is_running:
            return
        host = self.window()
        if not hasattr(host, "set_player_fullscreen"):
            logger.error("主窗口不支持播放器全屏")
            return
        self._fullscreen = True
        self.video_widget.fullscreen_active = True
        self.title_label.hide()
        self.episode_panel.hide()
        self.extra_controls_widget.hide()
        self.fullscreen_btn.setText("退出全屏")
        self.video_widget.setMinimumSize(1, 1)
        host.set_player_fullscreen(True)
        self.video_widget.setFocus()

    def _exit_fullscreen(self, restart: bool = True) -> None:
        """恢复普通页面布局；兼容参数不改变“不重启播放器”的行为。"""
        # restart 参数仅为兼容旧调用保留；全屏切换绝不重启/停止 MPV。
        if not self._fullscreen:
            return
        host = self.window()
        self._fullscreen = False
        self.video_widget.fullscreen_active = False
        self.title_label.show()
        self.episode_panel.show()
        self.extra_controls_widget.show()
        self.fullscreen_btn.setText("全屏")
        self.video_widget.setMinimumSize(640, 360)
        if hasattr(host, "set_player_fullscreen"):
            host.set_player_fullscreen(False)
        self.video_widget.setFocus()

    def _refresh_favorite_state(self) -> None:
        """从仓储读取当前作品收藏状态并更新收藏按钮。"""
        if not self._work:
            self.favorite_btn.setText("☆ 收藏")
            return
        try:
            from database import repository as repo
            self.favorite_btn.setText("★ 已收藏" if repo.is_favorite(self._work.title) else "☆ 收藏")
        except Exception:
            logger.exception("读取收藏状态失败")

    def _toggle_favorite(self) -> None:
        """反转当前作品收藏状态；没有作品或写入失败时不继续更新。"""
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
        """在播放器页面子控件范围内注册暂停、寻址、音量和全屏快捷键。"""
        shortcuts = [
            ("Space", self.toggle_pause),
            ("Right", lambda: self._seek_relative(10)),
            ("Left", lambda: self._seek_relative(-10)),
            ("Up", lambda: self._change_volume(5)),
            ("Down", lambda: self._change_volume(-5)),
            ("F", self._toggle_fullscreen),
            ("F11", self._toggle_fullscreen),
            ("Escape", self._exit_fullscreen),
        ]
        self._shortcuts = []
        for sequence, callback in shortcuts:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    def _seek_relative(self, seconds: int) -> None:
        """仅在播放器运行时按相对秒数调整播放位置。"""
        if self.player.is_running:
            self.player.seek(seconds, absolute=False)

    def _change_volume(self, delta: int) -> None:
        """按增量调整音量滑块，并限制在其定义的范围内。"""
        self.volume_slider.setValue(max(0, min(100, self.volume_slider.value() + delta)))

    def _on_volume_changed(self, value: int) -> None:
        """将音量滑块变化传给正在运行的播放器后端。"""
        if self.player.is_running:
            self.player.set_volume(value)

    def _refresh_tracks(self) -> None:
        """读取后端音轨信息，分别填充音频和字幕选择框。"""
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
        """选择有效音频项时请求后端切换音轨。"""
        if index >= 0 and self.player.is_running:
            track_id = self.audio_track_combo.itemData(index)
            if track_id is not None:
                self.player.select_track("aid", track_id)

    def _on_subtitle_track_changed(self, index: int) -> None:
        """选择有效字幕项时请求后端切换字幕轨。"""
        if index >= 0 and self.player.is_running:
            self.player.select_track("sid", self.subtitle_track_combo.itemData(index))

    def _on_seek(self, value: int) -> None:
        """将进度滑块的千分比位置换算为绝对秒数并跳转。"""
        if self.player.is_running and self.player.duration > 0:
            self.player.seek(self.player.duration * value / 1000)

    @Slot(QListWidgetItem)
    def _on_episode_double_clicked(self, item: QListWidgetItem) -> None:
        """从列表项附带的数据读取季集号并开始播放。"""
        self.play_episode(*item.data(Qt.UserRole))

    def _save_progress(self, position: float | None = None,
                       duration: float | None = None) -> None:
        """将当前播放位置写入本地进度记录；缺少作品或剧集时不操作。"""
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
        """定时同步进度显示、处理后端退出/EOF，并保存播放进度。"""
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
        # 只有后端明确报告 EOF 才自动连播；缓冲、seek 到片尾和网络抖动不触发。
        if (self.auto_next_check.isChecked() and not self._auto_advanced_current
                and self.player.ended):
            self._auto_advanced_current = True
            self.play_next()
            return
        self._save_progress(pos, dur)

    def _retry_current(self) -> None:
        """使用当前线路和已保存进度重新启动后端，并恢复基本控件状态。"""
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
        """清理当前剧集、线路和进度展示，恢复播放器空页面提示。"""
        self.title_label.setText("视频播放")
        self.video_placeholder.show()
        self.retry_btn.setVisible(False)
        self.time_label.setText("00:00 / 00:00")
        self.seek_slider.setValue(0)
        self._current = None
        self._current_url = None
        self._current_resources = []
        self.resource_combo.clear()
        self.resource_combo.setEnabled(False)
        self.favorite_btn.setText("☆ 收藏")

    def stop_playback(self) -> None:
        """停止进度定时器及后端，保存可用进度并清理当前播放状态。"""
        self._progress_timer.stop()
        if self.player.is_running and self._current:
            self._save_progress()
        if self._fullscreen:
            self._exit_fullscreen(restart=False)
        self.player.stop()
        self._current = None
        self._current_url = None
        self._current_resources = []
        self.resource_combo.clear()
        self.resource_combo.setEnabled(False)
        self.play_pause_btn.setText("▶ 播放")
        self.title_label.setText(f"播放 · {self._work.title}" if self._work else "视频播放")
        self.retry_btn.setVisible(False)
        self.time_label.setText("00:00 / 00:00")
        self.seek_slider.setValue(0)
        self.video_placeholder.show()


def _fmt(seconds: float) -> str:
    """将播放秒数格式化为分秒文本。"""
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"
