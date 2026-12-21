"""影视详情页：海报、中英文名、年份地区类型、简介、季数集数、资源来源、完整度。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core.episodes.episode_service import EpisodeService
from core.models import Work
from ui.app_state import AppState


class PosterWidget(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("poster")
        self.setFixedSize(220, 320)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        self.name = QLabel(title[:2])
        self.name.setObjectName("poster_title")
        self.name.setAlignment(Qt.AlignCenter)
        hint = QLabel("海报\n封面")
        hint.setObjectName("poster_hint")
        hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.name)
        layout.addWidget(hint)

    def set_title(self, title: str) -> None:
        self.name.setText(title[:2])


class DetailPage(QWidget):
    view_episodes_requested = Signal()

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("detail_page")
        self.state = state
        self.state.work_changed.connect(self.on_work_changed)
        self._build_ui()
        self._show_empty()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 36)
        root.setSpacing(20)

        self.title_label = QLabel("影视详情")
        self.title_label.setObjectName("page_title")
        root.addWidget(self.title_label)

        top = QHBoxLayout()
        top.setSpacing(28)
        self.poster = PosterWidget("??")
        top.addWidget(self.poster)

        info = QVBoxLayout()
        info.setSpacing(10)
        self.original_label = QLabel("")
        self.original_label.setObjectName("page_subtitle")
        self.meta_label = QLabel("")
        self.meta_label.setObjectName("card_subtitle")
        self.synopsis_label = QLabel("")
        self.synopsis_label.setObjectName("card_subtitle")
        self.synopsis_label.setWordWrap(True)
        self.completeness_label = QLabel("")
        self.completeness_label.setObjectName("card_subtitle")
        self.completeness_label.setWordWrap(True)
        self.view_btn = QPushButton("查看剧集列表 →")
        self.view_btn.setObjectName("primary_button")
        self.view_btn.setFixedWidth(180)
        self.view_btn.clicked.connect(self.view_episodes_requested.emit)
        self.view_btn.setEnabled(False)
        info.addWidget(self.original_label)
        info.addWidget(self.meta_label)
        info.addWidget(self.synopsis_label)
        info.addSpacing(8)
        info.addWidget(self.completeness_label)
        info.addSpacing(12)
        info.addWidget(self.view_btn, alignment=Qt.AlignLeft)
        info.addStretch(1)
        top.addLayout(info)
        root.addLayout(top)

        source_card = QFrame()
        source_card.setObjectName("card")
        sl = QVBoxLayout(source_card)
        st = QLabel("资源来源")
        st.setObjectName("section_title")
        self.source_label = QLabel("")
        self.source_label.setObjectName("card_subtitle")
        self.source_label.setWordWrap(True)
        sl.addWidget(st)
        sl.addWidget(self.source_label)
        root.addWidget(source_card)
        root.addStretch(1)

    def on_work_changed(self, work: Work | None) -> None:
        if work is None:
            self._show_empty()
            return
        self.title_label.setText(work.title)
        self.poster.set_title(work.title)
        self.original_label.setText(work.original_title or "原名：—")
        parts = []
        if work.year:
            parts.append(str(work.year))
        if work.region:
            parts.append(work.region)
        if work.genre:
            parts.append(" / ".join(work.genre))
        # 类型与季数只展示真实识别到的信息，不写死「电视剧 · 第1季」。
        seasons = work.season_numbers()
        if seasons:
            parts.append("季：" + "、".join(f"第{s}季" for s in seasons))
        if not parts:
            parts.append("元数据未识别")
        self.meta_label.setText("  ·  ".join(parts))
        self.synopsis_label.setText("剧情简介：" + (work.synopsis or "暂无简介"))

        rep = EpisodeService(work.title).completeness(work)
        found = f"已找到 {rep.found} 集" if not rep.expected else f"已找到 {rep.found} / {rep.expected} 集"
        self.completeness_label.setText(
            f"剧集完整度（第{rep.season}季）：{found}  ·  可播放 {rep.playable} 集  ·  缺失 {rep.missing} 集\n"
            "（数据来自实际解析结果）"
        )
        platforms = {r.platform.label for e in work.sorted_episodes() for r in e.resources}
        self.source_label.setText(
            "已识别平台：" + "、".join(sorted(platforms)) if platforms else "尚未解析到资源来源"
        )
        self.view_btn.setEnabled(True)

    def _show_empty(self) -> None:
        self.title_label.setText("影视详情")
        self.original_label.setText("请先在全网搜索中选择一部影视作品")
        self.meta_label.setText("")
        self.synopsis_label.setText("")
        self.completeness_label.setText("")
        self.source_label.setText("")
        self.view_btn.setEnabled(False)
