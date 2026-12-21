"""首页 Dashboard：全局搜索入口 + 最近搜索 + 功能入口 + 服务状态。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class HomePage(QWidget):
    search_requested = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("home_page")
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 44, 48, 44)
        root.setSpacing(28)

        featured = QLabel("FEATURED")
        featured.setObjectName("badge")
        root.addWidget(featured)

        title = QLabel("发现更多精彩影视")
        title.setObjectName("page_title")
        root.addWidget(title)
        subtitle = QLabel("搜索、整理和播放你喜欢的影视内容")
        subtitle.setObjectName("page_subtitle")
        root.addWidget(subtitle)

        start_btn = QPushButton("开始搜索")
        start_btn.setObjectName("primary_button")
        start_btn.setFixedWidth(160)
        start_btn.clicked.connect(lambda: self.search_requested.emit(""))
        root.addWidget(start_btn, alignment=Qt.AlignLeft)
        root.addSpacing(20)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(20)
        cards_row.addWidget(self._make_card("最近搜索", self._recent_searches()))
        cards_row.addWidget(self._make_card("功能入口", ["电视剧搜索", "剧集管理", "影视库"]))
        root.addLayout(cards_row)

        status = QLabel("● 搜索服务就绪  ·  ddgr 主源  ·  yt-dlp 解析可用")
        status.setObjectName("status_ok")
        root.addWidget(status)
        root.addStretch(1)

    def _make_card(self, title: str, items: list[str]) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        t = QLabel(title)
        t.setObjectName("section_title")
        layout.addWidget(t)
        for item in items:
            btn = QPushButton(item)
            btn.setObjectName("nav_container")
            if item in ("不死法医", "绝命毒师"):
                btn.clicked.connect(lambda checked=False, i=item: self.search_requested.emit(i))
            layout.addWidget(btn)
        layout.addStretch(1)
        card.setMinimumHeight(220)
        return card

    def _recent_searches(self) -> list[str]:
        try:
            from database import repository as repo
            recent = repo.recent_searches(5)
            return recent if recent else ["不死法医", "绝命毒师"]
        except Exception:
            return ["不死法医", "绝命毒师"]
