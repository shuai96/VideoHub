"""本地影视库、收藏与观看历史页面。"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from ui.app_state import AppState

logger = logging.getLogger(__name__)


class LibraryPage(QWidget):
    """按指定模式展示本地作品库、收藏或观看历史。"""

    play_requested = Signal(int, int)
    work_opened = Signal()

    def __init__(self, state: AppState, mode: str, parent=None) -> None:
        """校验列表模式，建立双击/刷新交互并立即加载本地数据。"""
        super().__init__(parent)
        if mode not in ("history", "favorites", "library"):
            raise ValueError("unsupported library page mode")
        self.state = state
        self.mode = mode
        self.setObjectName(f"{mode}_page")
        layout = QVBoxLayout(self)
        self.title = QLabel({"history": "观看历史", "favorites": "我的收藏", "library": "影视库"}[mode])
        self.title.setObjectName("page_title")
        layout.addWidget(self.title)
        self.status = QLabel("正在加载…")
        self.status.setObjectName("page_subtitle")
        layout.addWidget(self.status)
        self.items = QListWidget()
        self.items.itemDoubleClicked.connect(self._open_item)
        layout.addWidget(self.items, 1)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setObjectName("control_button")
        self.refresh_button.clicked.connect(self.refresh)
        layout.addWidget(self.refresh_button)
        self.refresh()

    def refresh(self) -> None:
        """清空并重新查询当前模式的数据，错误时在页面状态区报告。"""
        self.items.clear()
        try:
            from database import repository as repo
            if self.mode == "history":
                rows = repo.list_watch_history()
                for row in rows:
                    total = row["duration"] or 0
                    position = row["position"] or 0
                    text = (
                        f'{row["title"]}  ·  S{row["season"]}E{row["number"]:02d} '
                        f'· {_fmt(position)} / {_fmt(total)}'
                    )
                    item = QListWidgetItem(text)
                    item.setData(Qt.UserRole, (row["title"], row["season"], row["number"]))
                    self.items.addItem(item)
            else:
                rows = repo.list_favorites() if self.mode == "favorites" else repo.list_works()
                for row in rows:
                    suffix = f' ({row["year"]})' if row["year"] else ""
                    item = QListWidgetItem(row["title"] + suffix)
                    item.setData(Qt.UserRole, row["title"])
                    self.items.addItem(item)
            self.status.setText(f"共 {self.items.count()} 条记录")
        except Exception as exc:
            logger.exception("加载本地影视列表失败")
            self.status.setText(f"加载失败：{exc}")

    def _open_item(self, item: QListWidgetItem) -> None:
        """从选中项恢复本地作品；历史项请求播放，其他项请求打开详情。"""
        try:
            from database import repository as repo
            data = item.data(Qt.UserRole)
            title = data[0] if self.mode == "history" else data
            work = repo.load_work(title)
            if work is None:
                self.status.setText("本地记录不存在，请重新搜索该作品。")
                return
            self.state.set_work(work)
            if self.mode == "history":
                _, season, number = data
                self.play_requested.emit(season, number)
            else:
                self.work_opened.emit()
        except Exception as exc:
            logger.exception("打开本地影视记录失败")
            self.status.setText(f"打开失败：{exc}")


def _fmt(seconds: float) -> str:
    """将非负秒数格式化为时分秒或分秒字符串。"""
    value = max(0, int(seconds or 0))
    hours, rem = divmod(value, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"
