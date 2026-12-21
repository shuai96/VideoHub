"""全网搜索页：搜索框 + 结果列表（信号驱动，无 QThread）。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from core.models import ResultCategory, SearchResult


class SearchPage(QWidget):
    search_requested = Signal(str)
    open_detail_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("search_page")
        self._results_data: list[SearchResult] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 36)
        root.setSpacing(20)

        title = QLabel("全网搜索")
        title.setObjectName("page_title")
        root.addWidget(title)

        bar = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setObjectName("search_input")
        self.input.setPlaceholderText("搜索电影、电视剧、动漫...")
        self.input.returnPressed.connect(self._on_search_clicked)
        self.search_btn = QPushButton("搜索")
        self.search_btn.setObjectName("search_button")
        self.search_btn.clicked.connect(self._on_search_clicked)
        bar.addWidget(self.input)
        bar.addWidget(self.search_btn)
        root.addLayout(bar)

        self.status = QLabel("输入影视名称开始搜索，结果将统一展示所有平台。")
        self.status.setObjectName("page_subtitle")
        root.addWidget(self.status)

        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self._on_item_double_clicked)
        root.addWidget(self.results)

    def _on_search_clicked(self) -> None:
        query = self.input.text().strip()
        if not query:
            self.input.setFocus()
            return
        self.status.setText(f"正在搜索：{query} ...")
        self.results.clear()
        self._results_data = []
        self.search_requested.emit(query)

    def set_query(self, query: str) -> None:
        self.input.setText(query)
        if query:
            self._on_search_clicked()

    def on_results(self, results: list[SearchResult], examined: int | None = None) -> None:
        if results:
            extra = f"（已探测 {examined} 条视频候选）" if examined is not None else ""
            self.status.setText(f"找到 {len(results)} 个可播放源{extra}，双击查看影视详情")
        else:
            extra = f"已探测 {examined} 条视频候选，" if examined is not None else ""
            self.status.setText(f"{extra}未找到可播放源。可换个剧名或稍后重试。")
        self._results_data = []
        for r in results:
            badge = {
                ResultCategory.WORK: "作品", ResultCategory.COLLECTION: "合集",
                ResultCategory.RESOURCE: "资源", ResultCategory.INFO: "资讯",
            }.get(r.category, "其他")
            item = QListWidgetItem(f"[{badge}] [{r.platform.label}] {r.title}")
            item.setToolTip(f"{r.url}\n{r.snippet}")
            self.results.addItem(item)
            self._results_data.append(r)

    def on_error(self, message: str) -> None:
        self.status.setText(f"搜索失败：{message}")

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        row = self.results.row(item)
        if 0 <= row < len(self._results_data):
            self.open_detail_requested.emit(self._results_data[row])

