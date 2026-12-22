"""首页 Dashboard：全局搜索入口 + 最近搜索 + 功能入口 + 真实服务状态。

所有展示内容均来自真实数据：最近搜索读数据库，服务状态实际执行 --version 探测。
"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRunnable, QThreadPool
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

logger = logging.getLogger(__name__)

# 功能入口 → 导航 key（真实页面跳转，不是占位文案）
_FEATURE_ENTRIES = [
    ("影视库", "library"),
]




class _DiscoverySignals(QObject):
    """影视目录任务完成时返回代次、分类和两组目录数据。"""

    finished = Signal(int, str, object, object)


class _DiscoveryTask(QRunnable):
    """后台读取真实热门/最新目录，不在 UI 线程发起 HTTP 请求。"""

    def __init__(self, generation: int, category: str) -> None:
        """记录本次目录查询的代次和分类，以便主线程识别过期结果。"""
        super().__init__()
        self.generation = generation
        self.category = category
        self.signals = _DiscoverySignals()

    def run(self) -> None:
        """在线程池请求热门和最新条目，并通过信号回传结果或空列表。"""
        try:
            from core.metadata.tmdb_provider import TMDbProvider

            provider = TMDbProvider()
            popular = provider.discover(self.category, latest=False, limit=6)
            latest = provider.discover(self.category, latest=True, limit=6)
            self.signals.finished.emit(self.generation, self.category, popular, latest)
        except Exception:
            logger.exception("读取首页影视发现数据失败")
            self.signals.finished.emit(self.generation, self.category, [], [])


class HomePage(QWidget):
    """首页搜索/导航入口、最近观看列表、目录发现区和工具状态展示。"""

    search_requested = Signal(str)
    navigate_requested = Signal(str)
    continue_requested = Signal(str, int, int)

    def __init__(self, parent=None) -> None:
        """创建单线程目录池并延迟安排工具探测和初始目录查询。"""
        super().__init__(parent)
        self.setObjectName("home_page")
        self._discovery_pool = QThreadPool(self)
        self._discovery_pool.setMaxThreadCount(1)
        self._discovery_generation = 0
        self._active_discovery_task = None
        self._build_ui()
        # 探测放到事件循环里执行，避免阻塞窗口构造。
        QTimer.singleShot(0, self.refresh_status)
        QTimer.singleShot(0, lambda: self.refresh_discovery("all"))

    def _build_ui(self) -> None:
        """构建首页各卡片、分类按钮和工具链状态区。"""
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
        root.addWidget(self._make_discovery_card())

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
        """创建最近观看卡片并填入从本地历史读取的项目。"""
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
        """将最近观看记录转换为按钮；点击时发出继续观看信号。"""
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
        """依据功能入口配置创建导航按钮卡片。"""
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

    def _make_discovery_card(self) -> QFrame:
        """首页热门、最新和分类入口；没有元数据来源时显示明确空状态。"""
        card = QFrame()
        card.setObjectName("card")
        root = QVBoxLayout(card)
        header = QHBoxLayout()
        title = QLabel("影视发现")
        title.setObjectName("section_title")
        header.addWidget(title)
        header.addStretch(1)
        self.discovery_status = QLabel("正在读取影视目录…")
        self.discovery_status.setObjectName("card_subtitle")
        header.addWidget(self.discovery_status)
        root.addLayout(header)

        categories = QHBoxLayout()
        for label, key in (("全部", "all"), ("电影", "movie"), ("电视剧", "series"),
                           ("动漫", "anime"), ("综艺", "variety")):
            button = QPushButton(label)
            button.setObjectName("control_button")
            button.clicked.connect(lambda checked=False, value=key: self.refresh_discovery(value))
            categories.addWidget(button)
        categories.addStretch(1)
        root.addLayout(categories)

        columns = QHBoxLayout()
        popular_box = QVBoxLayout()
        latest_box = QVBoxLayout()
        popular_title = QLabel("热门推荐")
        popular_title.setObjectName("section_title")
        latest_title = QLabel("最新影视")
        latest_title.setObjectName("section_title")
        popular_box.addWidget(popular_title)
        latest_box.addWidget(latest_title)
        self.popular_layout = popular_box
        self.latest_layout = latest_box
        columns.addLayout(popular_box, 1)
        columns.addLayout(latest_box, 1)
        root.addLayout(columns)
        return card

    def refresh_discovery(self, category: str = "all") -> None:
        """异步加载 TMDb 目录；无凭据时保持真实空状态。"""
        self._discovery_generation += 1
        task = _DiscoveryTask(self._discovery_generation, category)
        task.signals.finished.connect(self._on_discovery_finished)
        self._active_discovery_task = task
        self.discovery_status.setText("正在加载热门和最新影视…")
        self._discovery_pool.start(task)

    def _on_discovery_finished(self, generation: int, category: str,
                               popular: list, latest: list) -> None:
        """仅渲染最新代次的目录结果，防止过期响应覆盖当前分类。"""
        if generation != self._discovery_generation:
            return
        self._clear_layout(self.popular_layout)
        self._clear_layout(self.latest_layout)
        if not popular and not latest:
            self.discovery_status.setText("请在设置中配置 TMDb Token；未配置时不展示虚构数据。")
            return
        self.discovery_status.setText(f"目录来源：TMDb · 分类：{category}")
        self._render_discovery_items(self.popular_layout, popular)
        self._render_discovery_items(self.latest_layout, latest)

    @staticmethod
    def _clear_layout(layout) -> None:
        """保留布局首项标题，移除并延迟销毁其余子控件。"""
        while layout.count() > 1:
            item = layout.takeAt(1)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _render_discovery_items(self, layout, items: list[dict]) -> None:
        """将最多六条目录记录渲染为触发搜索的按钮。"""
        if not items:
            empty = QLabel("暂无可展示内容")
            empty.setObjectName("card_subtitle")
            layout.addWidget(empty)
            return
        for item in items[:6]:
            title = str(item.get("title") or "").strip()
            year = str(item.get("year") or "")
            if not title:
                continue
            button = QPushButton(f"{title}  {year}".strip())
            button.setObjectName("nav_container")
            button.setToolTip("搜索并打开影视详情：" + title)
            button.clicked.connect(
                lambda checked=False, name=title, release=year:
                    self.search_requested.emit(f"{name} {release}".strip())
            )
            layout.addWidget(button)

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
