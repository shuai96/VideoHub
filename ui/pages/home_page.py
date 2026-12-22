"""首页 Dashboard：全局搜索入口 + 最近搜索 + 功能入口 + 真实服务状态。

所有展示内容均来自真实数据：最近搜索读数据库，服务状态实际执行 --version 探测。
"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

logger = logging.getLogger(__name__)

# 功能入口 → 导航 key（真实页面跳转，不是占位文案）
_FEATURE_ENTRIES = [
    ("影视库", "library"),
]


class HomePage(QWidget):
    search_requested = Signal(str)
    navigate_requested = Signal(str)
    continue_requested = Signal(str, int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("home_page")
        self._build_ui()
        # 探测放到事件循环里执行，避免阻塞窗口构造。
        QTimer.singleShot(0, self.refresh_status)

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
        self.recent_card = self._make_recent_card()
        cards_row.addWidget(self.recent_card)
        cards_row.addWidget(self._make_feature_card())
        root.addLayout(cards_row)

        status_row = QHBoxLayout()
        self.status = QLabel("正在检测搜索 / 解析 / 播放工具链…")
        self.status.setObjectName("page_subtitle")
        self.status.setWordWrap(True)
        status_row.addWidget(self.status, stretch=1)
        recheck = QPushButton("重新检测")
        recheck.setObjectName("control_button")
        recheck.clicked.connect(self.refresh_status)
        status_row.addWidget(recheck, alignment=Qt.AlignRight)
        root.addLayout(status_row)
        root.addStretch(1)

    def _make_recent_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        t = QLabel("继续观看")
        t.setObjectName("section_title")
        layout.addWidget(t)
        self.recent_layout = layout
        self._fill_recent()
        layout.addStretch(1)
        card.setMinimumHeight(220)
        return card

    def _fill_recent(self) -> None:
        recent = self._recent_watches()
        if not recent:
            empty = QLabel("暂无观看记录")
            empty.setObjectName("card_subtitle")
            self.recent_layout.addWidget(empty)
            return
        for row in recent:
            title = row["title"]
            season, number = row["season"], row["number"]
            position = _fmt(row["position"] or 0)
            duration = _fmt(row["duration"] or 0)
            label = f"{title}  ·  S{season}E{number:02d}  ·  {position}/{duration}"
            btn = QPushButton(label)
            btn.setObjectName("nav_container")
            btn.setToolTip(f"继续观看：{label}")
            btn.clicked.connect(
                lambda checked=False, t=title, s=season, n=number:
                    self.continue_requested.emit(t, s, n)
            )
            self.recent_layout.addWidget(btn)

    def _make_feature_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        t = QLabel("功能入口")
        t.setObjectName("section_title")
        layout.addWidget(t)
        for text, key in _FEATURE_ENTRIES:
            btn = QPushButton(text)
            btn.setObjectName("nav_container")
            btn.clicked.connect(lambda checked=False, k=key: self.navigate_requested.emit(k))
            layout.addWidget(btn)
        layout.addStretch(1)
        card.setMinimumHeight(220)
        return card

    def refresh_status(self) -> None:
        """实际执行工具探测命令，按真实结果渲染状态。"""
        from core.toolchain import probe_all

        try:
            statuses = probe_all()
        except Exception as exc:
            logger.exception("工具链探测失败")
            self.status.setText(f"工具链检测失败：{exc}")
            return
        parts = [f"{'●' if s.available else '○'} {s.name}：{s.detail or '未获取到版本信息'}"
                 for s in statuses]
        self.status.setText("  ·  ".join(parts))
        self.status.setObjectName("status_ok" if all(s.available for s in statuses)
                                  else "page_subtitle")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def refresh_recent(self) -> None:
        """搜索历史变化后刷新卡片。"""
        while self.recent_layout.count() > 1:
            item = self.recent_layout.takeAt(1)
            w = item.widget()
            if w:
                w.deleteLater()
        self._fill_recent()
        self.recent_layout.addStretch(1)

    def _recent_watches(self) -> list[dict]:
        """读取真实观看进度；首页不使用虚构影视条目填充。"""
        try:
            from database import repository as repo
            return repo.list_watch_history(5)
        except Exception:
            logger.exception("读取最近观看记录失败")
            return []


def _fmt(seconds: float) -> str:
    """将秒数格式化为人类可读的播放位置。"""
    value = max(0, int(seconds or 0))
    hours, remainder = divmod(value, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
