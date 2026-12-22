"""通用占位页（P2 功能）。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class PlaceholderPage(QWidget):
    """呈现功能名称、规划阶段和简短说明的静态占位页面。"""

    def __init__(self, title: str, description: str, phase: str = "P2", parent=None) -> None:
        """依据传入文案构建占位卡片，不创建额外交互或数据状态。"""
        super().__init__(parent)
        self.setObjectName("placeholder_page")
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 44, 48, 44)
        root.setSpacing(18)
        t = QLabel(title)
        t.setObjectName("page_title")
        root.addWidget(t)
        badge = QLabel(phase + " 规划中")
        badge.setObjectName("badge")
        badge.setAlignment(Qt.AlignLeft)
        root.addWidget(badge)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        desc = QLabel(description)
        desc.setObjectName("card_subtitle")
        desc.setWordWrap(True)
        cl.addWidget(desc)
        root.addWidget(card)
        root.addStretch(1)
