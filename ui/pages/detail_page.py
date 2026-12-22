"""影视详情页：海报、中英文名、年份地区类型、简介、季数集数、资源来源、完整度。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from core.episodes.episode_service import EpisodeService
from core.models import Work
from ui.app_state import AppState


class PosterWidget(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("poster")
        self.setFixedSize(220, 320)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        self.image = QLabel()
        self.image.setFixedSize(220, 320)
        self.image.setScaledContents(True)
        self.image.hide()
        self.name = QLabel(title[:2])
        self.name.setObjectName("poster_title")
        self.name.setAlignment(Qt.AlignCenter)
        self.hint = QLabel("海报\n封面")
        self.hint.setObjectName("poster_hint")
        self.hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.image)
        layout.addWidget(self.name)
        layout.addWidget(self.hint)
        self._network = QNetworkAccessManager(self)
        self._network.finished.connect(self._on_image_loaded)

    def set_title(self, title: str) -> None:
        self.name.setText(title[:2])

    def set_poster_url(self, url: str) -> None:
        """异步加载真实元数据海报，不阻塞 Qt 主线程。"""
        if not url.startswith("https://"):
            self.image.clear()
            self.image.hide()
            self.name.show()
            self.hint.show()
            return
        self._network.get(QNetworkRequest(QUrl(url)))

    def _on_image_loaded(self, reply) -> None:
        try:
            if reply.error():
                return
            pixmap = QPixmap()
            if pixmap.loadFromData(bytes(reply.readAll())):
                self.image.setPixmap(pixmap)
                self.image.show()
                self.name.hide()
                self.hint.hide()
        finally:
            reply.deleteLater()


class DetailPage(QWidget):
    play_requested = Signal(int, int)

    def __init__(self, state: AppState, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("detail_page")
        self.state = state
        self.state.work_changed.connect(self.on_work_changed)
        self._build_ui()
        self._show_empty()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 36)
        root.setSpacing(20)

        self.title_label = QLabel("影视详情")
        self.title_label.setObjectName("page_title")
        root.addWidget(self.title_label)

        self.lookup_status = QLabel("输入影视名称，搜索后将在此展示影视详情。")
        self.lookup_status.setObjectName("page_subtitle")
        self.lookup_status.setWordWrap(True)
        root.addWidget(self.lookup_status)
        self.lookup_progress = QProgressBar()
        self.lookup_progress.setRange(0, 0)
        self.lookup_progress.setFormat("等待搜索")
        self.lookup_progress.hide()
        root.addWidget(self.lookup_progress)

        top = QHBoxLayout()
        top.setSpacing(28)
        self.poster = PosterWidget("??")
        top.addWidget(self.poster)

        info = QVBoxLayout()
        info.setSpacing(10)
        self.original_label = QLabel("")
        self.original_label.setObjectName("page_subtitle")
        self.meta_label = QLabel("")
        self.meta_label.setObjectName("card_subtitle")
        self.synopsis_label = QLabel("")
        self.synopsis_label.setObjectName("card_subtitle")
        self.synopsis_label.setWordWrap(True)
        self.cast_label = QLabel("")
        self.cast_label.setObjectName("card_subtitle")
        self.cast_label.setWordWrap(True)
        self.completeness_label = QLabel("")
        self.completeness_label.setObjectName("card_subtitle")
        self.completeness_label.setWordWrap(True)
        self.view_btn = QPushButton("立即播放 →")
        self.view_btn.setObjectName("primary_button")
        self.view_btn.setFixedWidth(180)
        self.view_btn.clicked.connect(self._play_first_episode)
        self.view_btn.setEnabled(False)
        info.addWidget(self.original_label)
        info.addWidget(self.meta_label)
        info.addWidget(self.synopsis_label)
        info.addWidget(self.cast_label)
        info.addSpacing(8)
        info.addWidget(self.completeness_label)
        info.addSpacing(12)
        info.addWidget(self.view_btn, alignment=Qt.AlignLeft)
        info.addStretch(1)
        top.addLayout(info)
        root.addLayout(top)

        source_card = QFrame()
        source_card.setObjectName("card")
        sl = QVBoxLayout(source_card)
        st = QLabel("资源来源")
        st.setObjectName("section_title")
        self.source_label = QLabel("")
        self.source_label.setObjectName("card_subtitle")
        self.source_label.setWordWrap(True)
        sl.addWidget(st)
        sl.addWidget(self.source_label)
        root.addWidget(source_card)
        root.addStretch(1)

    def on_work_changed(self, work: Work | None) -> None:
        if work is None:
            self._show_empty()
            return
        self.title_label.setText(work.title)
        self.poster.set_title(work.title)
        self.poster.set_poster_url(work.poster_url)
        self.original_label.setText(work.original_title or "原名：—")
        parts = []
        if work.year:
            parts.append(str(work.year))
        if work.region:
            parts.append(work.region)
        if work.media_type:
            parts.append("电影" if work.media_type == "movie" else "电视剧")
        if work.genre:
            parts.append(" / ".join(work.genre))
        # 优先展示实际解析到的季；尚无剧集资源时才回退到元数据季数。
        seasons = work.season_numbers()
        if seasons:
            parts.append("季：" + "、".join(f"第{s}季" for s in seasons))
        elif work.seasons:
            parts.append(f"{work.seasons} 季（元数据）")
        if not parts:
            parts.append("元数据未识别")
        self.meta_label.setText("  ·  ".join(parts))
        self.synopsis_label.setText("剧情简介：" + (work.synopsis or "暂无简介"))
        people = []
        if work.director:
            people.append("导演：" + work.director)
        if work.cast:
            people.append("演员：" + "、".join(work.cast[:8]))
        self.cast_label.setText("  ·  ".join(people) if people else "演职员信息暂不可用")

        rep = EpisodeService(work.title).completeness(work)
        found = f"已找到 {rep.found} 集" if not rep.expected else f"已找到 {rep.found} / {rep.expected} 集"
        self.completeness_label.setText(
            f"剧集完整度（第{rep.season}季）：{found}  ·  可播放 {rep.playable} 集  ·  缺失 {rep.missing} 集\n"
            "（数据来自实际解析结果）"
        )
        source_counts: dict[str, int] = {}
        for episode in work.sorted_episodes():
            for resource in episode.resources:
                source_counts[resource.platform.label] = source_counts.get(resource.platform.label, 0) + 1
        source_summary = "、".join(
            f"{name} × {count}" for name, count in sorted(source_counts.items())
        )
        self.source_label.setText(
            f"已验证线路 {sum(source_counts.values())} 条：" + source_summary
            if source_counts else "尚未验证到可播放线路"
        )
        self.view_btn.setEnabled(any(ep.is_playable for ep in work.sorted_episodes()))
        self.lookup_progress.hide()
        self.lookup_status.setText("影视信息已整理；剧集资源来自已验证的可播放页面。")

    def begin_lookup(self, query: str) -> None:
        # 新作品查询开始时清空旧作品，避免失败后仍能误播上一次的内容。
        if self.state.work is not None:
            self.state.set_work(None)
        self._show_empty()
        self.title_label.setText(query)
        self.original_label.setText("正在并发检索影视信息与播放资源…")
        self.lookup_status.setText(f"正在检索：{query}")
        self.lookup_progress.setRange(0, 0)
        self.lookup_progress.setFormat("正在搜索多个来源…")
        self.lookup_progress.show()

    def set_lookup_status(self, message: str) -> None:
        self.lookup_status.setText(message)

    def set_verified_count(self, count: int) -> None:
        self.lookup_status.setText(f"已确认 {count} 个可播放资源页面，正在整理详情…")

    def set_validation_progress(self, done: int, total: int, success: int) -> None:
        self.lookup_progress.setRange(0, max(1, total))
        self.lookup_progress.setValue(min(done, total))
        self.lookup_progress.setFormat(f"资源验证：{done}/{total} · 成功 {success} 条")
        self.lookup_status.setText(f"正在验证资源；只有验证成功的线路会进入详情（{success} 条）。")

    def finish_lookup(self, work) -> None:
        self.lookup_progress.hide()
        if work is None:
            self.lookup_status.setText("没有检索到影视信息或可播放资源，请更换关键词重试。")

    def show_lookup_error(self, message: str) -> None:
        self.lookup_progress.hide()
        self.lookup_status.setText(f"搜索失败：{message}")

    def _play_first_episode(self) -> None:
        work = self.state.work
        if not work:
            return
        first = next((ep for ep in work.sorted_episodes() if ep.is_playable), None)
        if first:
            self.play_requested.emit(first.season, first.number)

    def _show_empty(self) -> None:
        self.title_label.setText("影视详情")
        self.original_label.setText("请在顶部搜索框输入电影、电视剧或动漫名称")
        self.meta_label.setText("")
        self.synopsis_label.setText("")
        self.cast_label.setText("")
        self.completeness_label.setText("")
        self.source_label.setText("")
        self.view_btn.setEnabled(False)
