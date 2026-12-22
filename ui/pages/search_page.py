"""全网搜索页：搜索框 + 结果列表（信号驱动，无 QThread）。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QProgressBar, QVBoxLayout, QWidget,
)

from core.models import ResultCategory, SearchResult


class SearchPage(QWidget):
    """搜索结果列表控件；通过信号提交查询并转发被点击的结果。"""

    search_requested = Signal(str)
    open_detail_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        """初始化结果缓存并建立搜索栏、验证进度条和结果列表。"""
        super().__init__(parent)
        self.setObjectName("search_page")
        self._results_data: list[SearchResult] = []
        self._build_ui()

    def _build_ui(self) -> None:
        """构建搜索输入、状态提示、验证进度和结果列表。"""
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

        self.validation_progress = QProgressBar()
        self.validation_progress.setObjectName("search_validation_progress")
        self.validation_progress.setRange(0, 100)
        self.validation_progress.setValue(0)
        self.validation_progress.setFormat("等待验证")
        self.validation_progress.hide()
        root.addWidget(self.validation_progress)

        self.results = QListWidget()
        self.results.itemClicked.connect(self._on_item_clicked)
        root.addWidget(self.results)

    def _on_search_clicked(self) -> None:
        """校验输入并清理旧结果，然后发出非空搜索请求。"""
        query = self.input.text().strip()
        if not query:
            self.input.setFocus()
            return
        self.status.setText(f"正在搜索：{query} ...")
        self.results.clear()
        self._results_data = []
        self.validation_progress.setRange(0, 0)
        self.validation_progress.setFormat("正在收集搜索结果…")
        self.validation_progress.show()
        self.search_requested.emit(query)

    def set_query(self, query: str) -> None:
        """设置输入框文本；非空时按普通提交流程启动搜索。"""
        self.input.setText(query)
        if query:
            self._on_search_clicked()

    def on_validation_started(self, total: int) -> None:
        """将进度条切换为指定候选数范围并归零。"""
        self.validation_progress.setRange(0, max(1, total))
        self.validation_progress.setValue(0)
        self.validation_progress.setFormat("正在验证：%v / %m")

    def on_validation_progress(self, done: int, total: int, success: int) -> None:
        """显示已检查数量、总数和可播放结果数。"""
        self.validation_progress.setRange(0, max(1, total))
        self.validation_progress.setValue(min(done, total))
        self.validation_progress.setFormat(
            f"验证进度：{done}/{total} · 可播放 {success} 条"
        )
        self.status.setText(
            f"正在验证视频页面：{done}/{total}，已确认 {success} 条可播放资源。"
        )

    def on_verified_results(self, results: list[SearchResult]) -> None:
        """只渲染已经完成验证且确实可播放的结果。"""
        self.results.clear()
        self._results_data = list(results)
        for result in results:
            badge = {
                ResultCategory.WORK: "作品", ResultCategory.COLLECTION: "合集",
                ResultCategory.RESOURCE: "视频", ResultCategory.INFO: "资讯",
            }.get(result.category, "其他")
            item = QListWidgetItem(
                f"[{badge}] [{result.platform.label}] {result.title}  ·  ✓ 已验证可播放"
            )
            item.setToolTip(f"{result.url}\n{result.snippet}")
            self.results.addItem(item)

    def on_results(self, results: list[SearchResult], examined: int | None = None,
                   playable_count: int | None = None) -> None:
        """渲染最终验证结果并显示完成统计或无可播放结果提示。"""
        self.on_verified_results(results)
        count = len(results)
        self.validation_progress.setRange(0, 1)
        self.validation_progress.setValue(1)
        self.validation_progress.setFormat(
            f"验证完成：{examined if examined is not None else count} 个页面 · 成功 {count} 条"
        )
        self.validation_progress.show()
        if count:
            self.status.setText(
                f"搜索完成：共验证 {examined if examined is not None else count} 个页面，"
                f"找到 {count} 个可播放资源；单击结果查看详情。"
            )
        else:
            self.status.setText(
                f"已验证 {examined if examined is not None else 0} 个页面，"
                "没有找到可播放资源。可换个剧名或稍后重试。"
            )

    def on_error(self, message: str) -> None:
        """隐藏验证进度条并展示搜索错误。"""
        self.validation_progress.hide()
        self.status.setText(f"搜索失败：{message}")

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        """按列表行号从结果缓存取回对象并发出详情打开信号。"""
        row = self.results.row(item)
        if 0 <= row < len(self._results_data):
            self.open_detail_requested.emit(self._results_data[row])

