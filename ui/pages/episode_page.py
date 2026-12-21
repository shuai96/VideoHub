"""剧集管理页：左侧剧集目录 + 右侧资源列表 + 完整度面板。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from core.episodes.episode_service import EpisodeService
from core.models import Episode, Work
from ui.app_state import AppState


class EpisodePage(QWidget):
    play_requested = Signal(int, int)

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("episode_page")
        self.state = state
        self.state.work_changed.connect(self.on_work_changed)
        self._current: dict[int, Episode] = {}
        self._selected: tuple[int, int] | None = None
        self._build_ui()
        self._show_empty()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 32, 48, 32)
        root.setSpacing(16)

        header = QHBoxLayout()
        self.title_label = QLabel("剧集管理")
        self.title_label.setObjectName("page_title")
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.completeness_label = QLabel("")
        self.completeness_label.setObjectName("card_subtitle")
        header.addWidget(self.completeness_label)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(20)

        left = QFrame()
        left.setObjectName("card")
        ll = QVBoxLayout(left)
        lt = QLabel("剧集目录")
        lt.setObjectName("section_title")
        ll.addWidget(lt)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("episode_scroll")
        self.grid_container = QWidget()
        self.grid = QGridLayout(self.grid_container)
        self.grid.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.grid_container)
        ll.addWidget(self.scroll)
        body.addWidget(left, stretch=3)

        right = QFrame()
        right.setObjectName("card")
        rl = QVBoxLayout(right)
        self.resource_title = QLabel("资源列表")
        self.resource_title.setObjectName("section_title")
        rl.addWidget(self.resource_title)
        self.resource_list = QListWidget()
        rl.addWidget(self.resource_list)
        self.play_btn = QPushButton("播放此集")
        self.play_btn.setObjectName("primary_button")
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self._on_play)
        rl.addWidget(self.play_btn)
        body.addWidget(right, stretch=2)
        root.addLayout(body)

    def on_work_changed(self, work: Work | None) -> None:
        if work is None:
            self._show_empty()
            return
        self.title_label.setText(f"{work.title} · 第{work.seasons or 1}季")
        eps = [e for e in work.sorted_episodes() if e.season == 1]
        self._current = {e.number: e for e in eps}

        rep = EpisodeService(work.title).completeness(work, season=1)
        self.completeness_label.setText(
            f"预期 {rep.expected or '?'} 集  |  已找到 {rep.found}  |  缺失 {rep.missing}  |  可播放 {rep.playable}"
        )

        self._clear_grid()
        total = rep.expected or (max(self._current) if self._current else 0)
        cols = 6
        for n in range(1, total + 1):
            ep = self._current.get(n)
            btn = QPushButton(f"{n:02d}")
            btn.setCheckable(True)
            if ep is None:
                btn.setText(f"{n:02d}\n缺")
                btn.setEnabled(False)
                btn.setObjectName("episode_cell_missing")
            elif not ep.is_playable:
                btn.setObjectName("episode_cell_unplayable")
            else:
                btn.setObjectName("episode_cell")
            btn.clicked.connect(lambda checked=False, num=n: self._select(num))
            self.grid.addWidget(btn, (n - 1) // cols, (n - 1) % cols)

        if self._current:
            self._select(min(self._current))
        else:
            self._show_no_resources()

    def _select(self, number: int) -> None:
        ep = self._current.get(number)
        if ep is None:
            return
        self._selected = (ep.season, number)
        self.resource_title.setText(f"第 {number:02d} 集 · 资源列表")
        self.resource_list.clear()
        for r in ep.resources:
            status = "可播放" if r.playable else ("待解析" if r.error else "无直链")
            duration = f"{r.duration // 60}分{r.duration % 60}秒" if r.duration else "时长未知"
            item = QListWidgetItem(f"[{r.platform.label}] {status}  ·  {duration}\n{r.title}")
            item.setToolTip(r.url)
            self.resource_list.addItem(item)
        self.play_btn.setEnabled(ep.is_playable)
        self.play_btn.setText("播放此集" if ep.is_playable else "此集暂无可播放资源")

    def _on_play(self) -> None:
        if self._selected:
            self.play_requested.emit(*self._selected)

    def _clear_grid(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _show_empty(self) -> None:
        self.title_label.setText("剧集管理")
        self.completeness_label.setText("")
        self._clear_grid()
        self.resource_list.clear()
        self.play_btn.setEnabled(False)
        self._current = {}

    def _show_no_resources(self) -> None:
        self.resource_list.clear()
        self.resource_list.addItem("尚未解析到剧集资源")
        self.play_btn.setEnabled(False)
