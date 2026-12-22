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

    def _render_results(self, results: list[SearchResult]) -> None:
        self.results.clear()
        self._results_data = list(results)
        for result in results:
            badge = {
                ResultCategory.WORK: "作品", ResultCategory.COLLECTION: "合集",
                ResultCategory.RESOURCE: "视频", ResultCategory.INFO: "资讯",
            }.get(result.category, "其他")
            verified = "✓ 可播放" if result.raw.get("verified_playable") else "待验证"
            item = QListWidgetItem(
                f"[{badge}] [{result.platform.label}] {result.title}  ·  {verified}"
            )
            item.setToolTip(f"{result.url}\n{result.snippet}")
            self.results.addItem(item)

    def on_candidates(self, results: list[SearchResult]) -> None:
        """搜索引擎候选先展示，播放验证在后台继续。"""
        self._render_results(results)
        self.status.setText(
            f"已找到 {len(results)} 个视频页面，正在验证播放源；"
            "双击任意结果可查看详情。"
        )

    def on_results(self, results: list[SearchResult], examined: int | None = None,
                   playable_count: int | None = None) -> None:
        self._render_results(results)
        count = len(results)
        playable = playable_count if playable_count is not None else count
        if count:
            self.status.setText(
                f"搜索完成：展示 {count} 个视频页面，其中 {playable} 个已验证可播放；"
                "双击查看详情。"
            )
        else:
            extra = f"已探测 {examined} 条视频候选，" if examined is not None else ""
            self.status.setText(
                f"{extra}没有找到可展示的视频页面。可换个剧名或稍后重试。"
            )

    def on_error(self, message: str) -> None:
        self.status.setText(f"搜索失败：{message}")

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        row = self.results.row(item)
        if 0 <= row < len(self._results_data):
            self.open_detail_requested.emit(self._results_data[row])

