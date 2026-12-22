"""主窗口：左侧导航 + 顶部搜索 + 内容栈。

搜索任务在 QThreadPool 后台执行，避免 yt-dlp 网络解析阻塞 Qt 主线程。
"""
from __future__ import annotations

import logging
import sys
from threading import Event

from PySide6.QtCore import Qt, QObject, QRunnable, QThreadPool, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from app.config import PROJECT_ROOT, settings
from core.models import SearchResult, Work
from ui.app_state import AppState
from ui.pages.detail_page import DetailPage
from ui.pages.episode_page import EpisodePage
from ui.pages.home_page import HomePage
from ui.pages.library_page import LibraryPage
from ui.pages.placeholder_page import PlaceholderPage
from ui.pages.player_page import PlayerPage
from ui.pages.settings_page import SettingsPage

logger = logging.getLogger(__name__)

NAV_ITEMS = [
    ("home", "🏠  发现 / 首页"),
    ("library", "👤  个人中心"),
    ("detail", "🎬  影视详情"),
    ("player", "▶  播放"),
    ("settings", "⚙  设置"),
]


class _SearchSignals(QObject):
    """工作线程向 Qt 主线程回传搜索及资源验证状态的信号集合。

    结果信号携带任务代次，接收端据此忽略已过期任务的迟到结果。
    """

    # 结束信号传递搜索结果对象；失败信号传递用于界面提示的错误文本。
    finished = Signal(int, object)
    failed = Signal(int, str)
    progress = Signal(int, str)
    verified_results = Signal(int, object)
    validation_progress = Signal(int, int, int, int)


class _SearchTask(QRunnable):
    """在线程池执行「搜索+可播放验证循环」，结果通过 Qt signal 回到 UI 线程。"""

    def __init__(self, query: str, generation: int) -> None:
        """创建一次搜索任务；代次用于忽略已过期任务的迟到信号。"""
        super().__init__()
        self.query = query
        self.generation = generation
        self.cancel_event = Event()
        self.signals = _SearchSignals()

    def cancel(self) -> None:
        """设置协作式取消标记，供搜索服务在网络/处理阶段检查。"""
        self.cancel_event.set()

    def run(self) -> None:
        """在线程池运行搜索，并通过信号传递进度、结果或异常。"""
        try:
            from core.search.search_service import SearchService
            outcome = SearchService().search_playable(
                self.query,
                progress_cb=lambda msg: self.signals.progress.emit(self.generation, msg),
                cancel_event=self.cancel_event,
                results_cb=lambda rows: self.signals.verified_results.emit(self.generation, rows),
                validation_progress_cb=lambda done, total, success: self.signals.validation_progress.emit(
                    self.generation, done, total, success
                ),
            )
            self.signals.finished.emit(self.generation, outcome)
        except Exception as exc:
            logger.exception("搜索任务失败")
            self.signals.failed.emit(self.generation, str(exc))


class _DetailTask(QRunnable):
    """从真实搜索结果解析剧集，不构造虚拟资源。

    搜索阶段已验证过的解析结果直接复用，避免重复 yt-dlp 解析。
    """

    def __init__(self, title: str, results: list[SearchResult], generation: int,
                 parsed: list | None = None) -> None:
        """保存详情解析输入；可复用搜索阶段已验证的解析结果。"""
        super().__init__()
        self.title = title
        self.results = results
        self.generation = generation
        self.parsed = parsed
        self.signals = _SearchSignals()

    def run(self) -> None:
        """整理真实搜索结果为作品详情，补充元数据并尽力保存本地记录。"""
        try:
            from core.episodes.episode_service import EpisodeService
            from core.models import ResultCategory
            from core.parser.resource_parser import parse_resources

            service = EpisodeService(self.title)
            if self.parsed is not None:
                parsed = self.parsed
            else:
                targets = [
                    r for r in self.results
                    if r.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
                    and service.is_relevant(f"{r.title} {r.snippet}")
                ]
                parsed = parse_resources([r.url for r in targets])
            work = service.build_work(self.results, parsed)
            try:
                from app.config import settings
                if settings.metadata_enabled:
                    from core.metadata.metadata_service import MetadataService
                    work = MetadataService().enrich(work)
            except Exception:
                logger.exception("影视元数据补充失败，继续使用搜索结果构建详情")
            try:
                from database import repository as repo
                work_id = repo.save_work(work)
                repo.save_metadata(work_id, work)
            except Exception:
                logger.exception("后台保存影视作品与剧集失败")
            self.signals.finished.emit(self.generation, work)
        except Exception as exc:
            logger.exception("影视详情解析失败")
            self.signals.failed.emit(self.generation, str(exc))


class MainWindow(QMainWindow):
    """应用主窗口，负责页面组装、导航以及后台任务与页面之间的协调。"""

    def __init__(self) -> None:
        """初始化共享状态、线程池和页面，并建立窗口级任务状态。"""
        super().__init__()
        self.setWindowTitle("VideoSearch — 全网视频搜索中心")
        self.resize(settings.window_width, settings.window_height)
        self.setMinimumSize(1100, 700)
        self.state = AppState(self)
        self._current_work: Work | None = None
        self._last_outcome = None
        self._search_timer: QTimer | None = None
        self._pending_query = ""
        self._search_generation = 0
        self._detail_generation = 0
        self._active_search_task: _SearchTask | None = None
        self._search_pool = QThreadPool(self)
        self._search_pool.setMaxThreadCount(2)
        self._player_fullscreen = False
        self._build_ui()

    def set_player_fullscreen(self, enabled: bool) -> None:
        """只切换应用窗口的呈现方式，不重建 MPV 的原生视频窗口。"""
        if self._player_fullscreen == enabled:
            return
        self._player_fullscreen = enabled
        if enabled:
            self._player_fullscreen_was_maximized = self.isMaximized()
            self._player_fullscreen_previous_geometry = self.geometry()
            self.sidebar.hide()
            self.topbar.hide()
            self.showFullScreen()
        else:
            if getattr(self, "_player_fullscreen_was_maximized", False):
                self.showMaximized()
            else:
                self.showNormal()
                previous = getattr(self, "_player_fullscreen_previous_geometry", None)
                if previous is not None:
                    self.setGeometry(previous)
            self.sidebar.show()
            self.topbar.show()

    def _build_ui(self) -> None:
        """构建侧边导航、顶部搜索栏和常驻页面栈。"""
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QWidget()
        self.sidebar = sidebar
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

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        topbar = QWidget()
        self.topbar = topbar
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
        self.cancel_search_button = QPushButton("取消搜索")
        self.cancel_search_button.setObjectName("control_button")
        self.cancel_search_button.setEnabled(False)
        self.cancel_search_button.clicked.connect(self._cancel_search)
        top_layout.addWidget(self.cancel_search_button)
        top_layout.addStretch(1)
        right_layout.addWidget(topbar)

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}

        home = HomePage()
        home.search_requested.connect(self._on_home_search)
        home.navigate_requested.connect(self.navigate)
        home.continue_requested.connect(self._on_continue_watching)
        self.home_page = home
        self._add_page("home", home)

        self.detail_page = DetailPage(self.state)
        self.detail_page.play_requested.connect(self._on_play_requested)
        self._add_page("detail", self.detail_page)

        self.episode_page = EpisodePage(self.state)
        self.episode_page.play_requested.connect(self._on_play_requested)
        self._add_page("episodes", self.episode_page)

        self.player_page = PlayerPage(self.state)
        self._add_page("player", self.player_page)

        self.library_page = LibraryPage(self.state, "library")
        self.library_page.work_opened.connect(lambda: self.navigate("detail"))
        self.history_page = LibraryPage(self.state, "history")
        self.history_page.play_requested.connect(self._on_play_requested)
        self.favorites_page = LibraryPage(self.state, "favorites")
        self.favorites_page.work_opened.connect(lambda: self.navigate("detail"))
        self.personal_center = QTabWidget()
        self.personal_center.setObjectName("personal_center_tabs")
        self.personal_center.addTab(self.library_page, "影视库")
        self.personal_center.addTab(self.history_page, "播放历史")
        self.personal_center.addTab(self.favorites_page, "收藏")
        self._add_page("library", self.personal_center)
        self._add_page("settings", SettingsPage())

        right_layout.addWidget(self.stack)
        root.addWidget(right)

        self.nav_buttons["home"].setChecked(True)
        self.stack.setCurrentWidget(self.pages["home"])

    def _add_page(self, key: str, widget: QWidget) -> None:
        """将页面加入键控映射和堆叠容器。"""
        self.pages[key] = widget
        self.stack.addWidget(widget)

    def _on_nav_clicked(self) -> None:
        """把导航按钮点击转换为对应页面键并交给 ``navigate``。"""
        btn = self.sender()
        if isinstance(btn, QPushButton):
            self.navigate(btn.objectName().replace("nav_", "", 1))

    def navigate(self, key: str) -> None:
        """切换到已注册页面；进入个人中心时刷新其中的本地列表。"""
        page = self.pages.get(key)
        btn = self.nav_buttons.get(key)
        if page is None or btn is None:
            return
        self.stack.setCurrentWidget(page)
        if key == "library":
            # 个人中心由影视库、播放历史、收藏三个标签组成。
            for child in (self.library_page, self.history_page, self.favorites_page):
                child.refresh()
        elif key in ("history", "favorites"):
            refresh = getattr(page, "refresh", None)
            if callable(refresh):
                refresh()
        if not btn.isChecked():
            btn.setChecked(True)

    def _on_top_search(self) -> None:
        """读取顶部输入框内容，非空时提交搜索。"""
        query = self.top_input.text().strip()
        if query:
            self._on_home_search(query)

    def _on_home_search(self, query: str) -> None:
        """处理首页搜索请求；有查询词时同步顶部输入框并启动搜索。"""
        if query:
            self.top_input.setText(query)
            self.navigate("detail")
            self._on_search_requested(query)
        else:
            self.top_input.setFocus()

    def _on_search_requested(self, query: str) -> None:
        """以短单次定时器调度搜索，保存当前待处理查询词。"""
        if self._search_timer is None:
            self._search_timer = QTimer(self)
            self._search_timer.setSingleShot(True)
            self._search_timer.timeout.connect(self._do_search)
        self._pending_query = query
        self._search_timer.start(30)

    def _do_search(self) -> None:
        """记录查询、作废旧任务代次并在线程池启动新搜索任务。"""
        query = self._pending_query
        if not query:
            return
        logger.info("UI 发起搜索：%s", query)
        try:
            from database import repository as repo
            repo.add_search(query)
            self.home_page.refresh_recent()
        except Exception:
            logger.exception("写入搜索历史失败")
        if self._active_search_task is not None:
            self._active_search_task.cancel()
        # 新搜索开始时废弃尚未完成的旧详情任务，避免旧结果覆盖新查询。
        self._detail_generation += 1
        self._search_generation += 1
        generation = self._search_generation
        self.navigate("detail")
        self.detail_page.begin_lookup(query)
        task = _SearchTask(query, generation)
        task.signals.finished.connect(self._on_search_finished)
        task.signals.failed.connect(self._on_search_failed)
        task.signals.progress.connect(self._on_search_progress)
        task.signals.verified_results.connect(self._on_verified_results)
        task.signals.validation_progress.connect(self._on_validation_progress)
        self._active_search_task = task
        self.cancel_search_button.setEnabled(True)
        self._search_pool.start(task)

    def _cancel_search(self) -> None:
        """请求活动搜索取消并推进代次，使后续迟到信号不再更新界面。"""
        if self._active_search_task is None:
            return
        self._active_search_task.cancel()
        self._search_generation += 1
        self._active_search_task = None
        self.cancel_search_button.setEnabled(False)
        self.detail_page.set_lookup_status("已请求取消搜索；正在结束当前网络请求…")

    def _on_search_progress(self, generation: int, message: str) -> None:
        """仅将当前搜索代次的进度消息显示在详情页。"""
        if generation == self._search_generation:
            self.detail_page.set_lookup_status(message)

    def _on_verified_results(self, generation: int, results: list[SearchResult]) -> None:
        """仅更新当前搜索任务已验证资源的计数。"""
        if generation == self._search_generation:
            # 只统计已验证成功的页面，不在独立搜索页展示候选结果。
            self.detail_page.set_verified_count(len(results))

    def _on_validation_progress(self, generation: int, done: int,
                                total: int, success: int) -> None:
        """将当前搜索的候选验证进度转发给详情页。"""
        if generation == self._search_generation:
            self.detail_page.set_validation_progress(done, total, success)

    def _on_search_finished(self, generation: int, outcome) -> None:
        """接收当前搜索结果；存在上下文时另起后台详情构建任务。"""
        if generation != self._search_generation:
            return
        logger.info("UI 搜索完成：%d 个可播放源（探测 %d 条候选）",
                    len(outcome.playable), outcome.examined)
        self._active_search_task = None
        self.cancel_search_button.setEnabled(False)
        self._last_outcome = outcome
        # 搜索完成后直接构建影视详情，不进入独立搜索结果页。
        if not outcome.context:
            self.detail_page.finish_lookup(None)
            return
        self.detail_page.set_lookup_status("资源验证完成，正在整理影视信息与剧集…")
        self._detail_generation += 1
        task = _DetailTask(
            self._pending_query, list(outcome.context), self._detail_generation,
            parsed=list(outcome.parsed),
        )
        task.signals.finished.connect(self._on_detail_finished)
        task.signals.failed.connect(self._on_detail_failed)
        self._search_pool.start(task)

    def _on_search_failed(self, generation: int, message: str) -> None:
        """展示当前搜索任务的错误，并清理活动任务与取消按钮状态。"""
        if generation != self._search_generation:
            return
        self._active_search_task = None
        self.cancel_search_button.setEnabled(False)
        self.detail_page.show_lookup_error(message)

    def _on_detail_finished(self, generation: int, work: Work) -> None:
        """接受当前详情任务结果，更新共享作品状态并刷新本地列表。"""
        if generation != self._detail_generation:
            return
        self._current_work = work
        self.state.set_work(work)
        self.library_page.refresh()
        self.favorites_page.refresh()
        if not work.episodes:
            self.detail_page.completeness_label.setText(
                "未从真实搜索结果中识别到剧集。请尝试搜索具体剧名或单集。"
            )

    def _on_detail_failed(self, generation: int, message: str) -> None:
        """展示当前详情解析任务的错误信息。"""
        if generation != self._detail_generation:
            return
        self.detail_page.show_lookup_error(message)
        self.detail_page.original_label.setText("真实资源解析失败")
        self.detail_page.completeness_label.setText(message)

    def _on_continue_watching(self, title: str, season: int, number: int) -> None:
        """从本地历史恢复作品，并切换到播放器继续指定剧集。"""
        try:
            from database import repository as repo
            work = repo.load_work(title)
            if work is None:
                self.detail_page.show_lookup_error("本地影视记录不存在，请重新搜索。")
                self.navigate("detail")
                return
            self.state.set_work(work)
            self.navigate("player")
            self.player_page.play_episode(season, number)
        except Exception as exc:
            logger.exception("继续观看失败")
            self.detail_page.show_lookup_error(str(exc))
            self.navigate("detail")

    def _on_play_requested(self, season: int, number: int) -> None:
        """响应详情/剧集页播放信号，导航到播放器并播放指定集。"""
        self.navigate("player")
        self.player_page.play_episode(season, number)

    def closeEvent(self, event) -> None:
        """关闭前停止播放、请求取消搜索，并最多等待线程池五秒。"""
        try:
            self.player_page.stop_playback()
            if self._active_search_task is not None:
                self._active_search_task.cancel()
            self._search_pool.waitForDone(5000)
        finally:
            super().closeEvent(event)


_INSTANCE_KEY = "videosearch_single_instance_7f3a9c"


def _preload_xcb_deps() -> None:
    """Qt xcb 插件依赖 libxcb-cursor.so.0。

    系统未安装 libxcb-cursor0 时，预加载项目内置副本（.deps/，来自官方 deb 解包），
    以 RTLD_GLOBAL 注册其 SONAME，使 libqxcb.so 的依赖得到满足。
    """
    import ctypes
    import ctypes.util

    if ctypes.util.find_library("xcb-cursor"):
        return
    bundled = (PROJECT_ROOT / ".deps" / "libxcb-cursor0" / "usr" / "lib"
               / "x86_64-linux-gnu" / "libxcb-cursor.so.0.0.0")
    if bundled.exists():
        try:
            ctypes.CDLL(str(bundled), mode=ctypes.RTLD_GLOBAL)
            logger.info("系统缺 libxcb-cursor0，已预加载内置副本：%s", bundled)
        except OSError as exc:
            logger.warning("预加载内置 libxcb-cursor 失败：%s", exc)
    else:
        logger.warning(
            "系统缺 libxcb-cursor0 且无内置副本，xcb 可能无法加载。"
            "可执行：sudo apt install libxcb-cursor0"
        )


def _ensure_embeddable_platform() -> None:
    """MPV --wid 只能嵌入 X11 窗口，Wayland 原生表面无法嵌入。

    Wayland 会话下强制 Qt 走 Xwayland(xcb)，使视频区成为真实 X11 窗口，
    MPV 得以嵌入 UI 内播放。用户显式指定 QT_QPA_PLATFORM 时尊重其选择。
    """
    import os

    explicit = os.environ.get("QT_QPA_PLATFORM")
    if explicit:
        if explicit == "xcb":
            _preload_xcb_deps()
        return
    if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
        _preload_xcb_deps()
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        logger.info("Wayland 会话：Qt 改用 xcb(Xwayland)，MPV 将嵌入界面内播放")
    elif os.environ.get("DISPLAY"):
        # X11 会话：Qt 默认即 xcb，同样确保依赖齐全
        _preload_xcb_deps()


def run_app(log_level: str | None = None, log_commands: bool | None = None) -> None:
    """执行应用启动、单实例检测、主题加载和 Qt 事件循环。"""
    from app.bootstrap import bootstrap

    bootstrap(log_level=log_level, log_commands=log_commands)
    _ensure_embeddable_platform()
    app = QApplication(sys.argv)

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
        """响应本地服务器的新连接，将已有窗口恢复并置于前台。"""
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
