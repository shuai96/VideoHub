"""主窗口：左侧导航 + 顶部搜索 + 内容栈。

设计要点：
- 单实例保护：重复启动只激活已有窗口，绝不开第二个（QLocalServer）。
- 搜索用 QTimer 延迟调度，不用 QThread，规避线程生命周期问题。
- 导航按钮从 sender().objectName() 解析 key，避开 lambda 闭包。
"""
from __future__ import annotations

import logging
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from app.config import PROJECT_ROOT, settings
from core.models import Work
from ui.app_state import AppState
from ui.pages.detail_page import DetailPage
from ui.pages.episode_page import EpisodePage
from ui.pages.home_page import HomePage
from ui.pages.placeholder_page import PlaceholderPage
from ui.pages.player_page import PlayerPage
from ui.pages.search_page import SearchPage
from ui.pages.settings_page import SettingsPage

logger = logging.getLogger(__name__)

NAV_ITEMS = [
    ("home", "🏠  发现 / 首页"),
    ("search", "🔍  全网搜索"),
    ("library", "📚  影视库"),
    ("detail", "🎬  影视详情"),
    ("episodes", "📺  剧集管理"),
    ("player", "▶  播放"),
    ("history", "🕐  观看历史"),
    ("favorites", "⭐  我的收藏"),
    ("settings", "⚙  设置"),
]


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("VideoSearch — 全网视频搜索中心")
        self.resize(settings.window_width, settings.window_height)
        self.setMinimumSize(1100, 700)
        self.state = AppState(self)
        self._current_work: Work | None = None
        self._search_timer: QTimer | None = None
        self._pending_query = ""
        self._build_ui()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 左侧导航
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        nav_layout = QVBoxLayout(sidebar)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)

        logo = QLabel("VideoSearch")
        logo.setObjectName("logo")
        nav_layout.addWidget(logo)

        nav_container = QWidget()
        nav_container.setObjectName("nav_container")
        nav_vbox = QVBoxLayout(nav_container)
        nav_vbox.setContentsMargins(0, 10, 0, 0)
        nav_vbox.setSpacing(2)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text in NAV_ITEMS:
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setObjectName(f"nav_{key}")
            btn.clicked.connect(self._on_nav_clicked)
            self.nav_group.addButton(btn)
            self.nav_buttons[key] = btn
            nav_vbox.addWidget(btn)
        nav_vbox.addStretch(1)
        nav_layout.addWidget(nav_container)
        root.addWidget(sidebar)

        # 右侧
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        topbar = QWidget()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(72)
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(36, 0, 36, 0)
        self.top_input = QLineEdit()
        self.top_input.setObjectName("search_input")
        self.top_input.setPlaceholderText("搜索电影、电视剧、动漫...")
        self.top_input.setFixedWidth(560)
        self.top_input.returnPressed.connect(self._on_top_search)
        top_layout.addWidget(self.top_input)
        top_layout.addStretch(1)
        right_layout.addWidget(topbar)

        # 内容栈
        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}

        home = HomePage()
        home.search_requested.connect(self._on_home_search)
        self._add_page("home", home)

        self.search_page = SearchPage()
        self.search_page.search_requested.connect(self._on_search_requested)
        self.search_page.open_detail_requested.connect(self._on_open_detail)
        self._add_page("search", self.search_page)

        self.detail_page = DetailPage(self.state)
        self.detail_page.view_episodes_requested.connect(lambda: self.navigate("episodes"))
        self._add_page("detail", self.detail_page)

        self.episode_page = EpisodePage(self.state)
        self.episode_page.play_requested.connect(self._on_play_requested)
        self._add_page("episodes", self.episode_page)

        self.player_page = PlayerPage(self.state)
        self._add_page("player", self.player_page)

        self._add_page("library", PlaceholderPage("影视库", "本地影视库，支持收藏、分类与快速检索。", "P2"))
        self._add_page("history", PlaceholderPage("观看历史", "记录观看过的影视与进度，支持继续观看。", "P2"))
        self._add_page("favorites", PlaceholderPage("我的收藏", "收藏的影视作品列表。", "P2"))
        self._add_page("settings", SettingsPage())

        right_layout.addWidget(self.stack)
        root.addWidget(right)

        self.nav_buttons["home"].setChecked(True)
        self.stack.setCurrentWidget(self.pages["home"])

    def _add_page(self, key: str, widget: QWidget) -> None:
        self.pages[key] = widget
        self.stack.addWidget(widget)

    def _on_nav_clicked(self) -> None:
        btn = self.sender()
        if isinstance(btn, QPushButton):
            self.navigate(btn.objectName().replace("nav_", "", 1))

    def navigate(self, key: str) -> None:
        page = self.pages.get(key)
        btn = self.nav_buttons.get(key)
        if page is None or btn is None:
            return
        self.stack.setCurrentWidget(page)
        if not btn.isChecked():
            btn.setChecked(True)

    def _on_top_search(self) -> None:
        query = self.top_input.text().strip()
        if query:
            self.navigate("search")
            self.search_page.set_query(query)

    def _on_home_search(self, query: str) -> None:
        self.navigate("search")
        if query:
            self.top_input.setText(query)
            self.search_page.set_query(query)
        else:
            self.top_input.setFocus()

    def _on_search_requested(self, query: str) -> None:
        if self._search_timer is None:
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.timeout.connect(self._do_search)
        self._pending_query = query
        self._search_timer.start(30)

    def _do_search(self) -> None:
        query = self._pending_query
        if not query:
            return
        from core.search.search_service import SearchService
        try:
            results = SearchService().search(query)
            self.search_page.on_results(results)
        except Exception as exc:
            logger.exception("搜索失败")
            self.search_page.on_error(str(exc))

    def _on_open_detail(self, title: str) -> None:
        """选中影视：先尝试真实搜索结果，构造 Work。"""
        from core.demo_data import build_work_for_title

        work = build_work_for_title(title)
        self._current_work = work
        self.state.set_work(work)
        self.navigate("detail")

    def _on_play_requested(self, season: int, number: int) -> None:
        self.navigate("player")
        self.player_page.play_episode(season, number)

    def closeEvent(self, event) -> None:
        try:
            self.player_page.stop_playback()
        finally:
            super().closeEvent(event)


_INSTANCE_KEY = "videosearch_single_instance_7f3a9c"


def run_app() -> None:
    from app.bootstrap import bootstrap

    bootstrap()
    app = QApplication(sys.argv)

    # 单实例：重复启动只激活已有窗口
    probe = QLocalSocket()
    probe.connectToServer(_INSTANCE_KEY)
    if probe.waitForConnected(300):
        probe.write(b"activate")
        probe.flush()
        probe.waitForBytesWritten(300)
        probe.disconnectFromServer()
        sys.exit(0)

    QLocalServer.removeServer(_INSTANCE_KEY)
    server = QLocalServer()
    server.listen(_INSTANCE_KEY)

    qss = PROJECT_ROOT / "ui" / "styles" / "dark.qss"
    if qss.exists():
        app.setStyleSheet(qss.read_text(encoding="utf-8"))

    window = MainWindow()

    def _activate() -> None:
        conn = server.nextPendingConnection()
        window.showNormal()
        window.raise_()
        window.activateWindow()
        if conn is not None:
            conn.deleteLater()

    server.newConnection.connect(_activate)
    window.show()
    code = app.exec()
    server.close()
    QLocalServer.removeServer(_INSTANCE_KEY)
    sys.exit(code)


if __name__ == "__main__":
    run_app()
