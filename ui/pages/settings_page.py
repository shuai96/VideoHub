"""设置页：搜索/解析/播放/数据/系统 五个区域 + 日志级别开关。"""
from __future__ import annotations

import logging

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QScrollArea,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from app.bootstrap import LOG_LEVEL_CHOICES, current_level_name, set_log_level
from app.config import settings

logger = logging.getLogger(__name__)


class SettingsPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("settings_page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 设置项较多，用滚动区承载，避免窗口高度不足时卡片被压缩裁切。
        scroll = QScrollArea()
        scroll.setObjectName("episode_scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(48, 36, 48, 36)
        root.setSpacing(16)
        scroll.setWidget(container)
        outer.addWidget(scroll)

        title = QLabel("设置")
        title.setObjectName("page_title")
        root.addWidget(title)

        sections = [
            ("搜索设置", f"搜索引擎：ddgr（主源）+ Bing（降级）\n超时：{settings.search_timeout}s  ·  结果数量：{settings.search_max_results}"),
            ("视频解析", f"yt-dlp：{settings.ytdlp_path}\n解析超时：{settings.parse_timeout}s  ·  并发：{settings.max_parse_workers}"),
            ("播放设置", f"MPV：{settings.mpv_path}\n默认音量：{settings.default_volume}  ·  播放速度：{settings.default_speed}x"),
            ("数据管理", f"数据库：{settings.db_path}\n搜索历史、观看历史、收藏记录均存于本地 SQLite"),
            ("系统设置", "主题：深色影视风格  ·  默认窗口：1440 × 900"),
        ]
        for name, desc in sections:
            card = QFrame()
            card.setObjectName("card")
            card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
            layout = QVBoxLayout(card)
            t = QLabel(name)
            t.setObjectName("section_title")
            d = QLabel(desc)
            d.setObjectName("card_subtitle")
            d.setWordWrap(True)
            layout.addWidget(t)
            layout.addWidget(d)
            root.addWidget(card)

        root.addWidget(self._build_log_card())
        root.addStretch(1)

    def _build_log_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        layout = QVBoxLayout(card)
        layout.setSpacing(12)
        t = QLabel("日志")
        t.setObjectName("section_title")
        layout.addWidget(t)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("日志级别"))
        self.level_box = QComboBox()
        self.level_box.setObjectName("log_level_box")
        self.level_box.addItems(LOG_LEVEL_CHOICES)
        current = current_level_name()
        self.level_box.setCurrentText(current if current in LOG_LEVEL_CHOICES else "INFO")
        self.level_box.currentTextChanged.connect(self._on_level_changed)
        row.addWidget(self.level_box)

        self.command_check = QCheckBox("打印每次执行的命令与结果")
        self.command_check.setChecked(settings.log_commands)
        self.command_check.toggled.connect(self._on_command_toggled)
        row.addWidget(self.command_check)

        row.addWidget(QLabel("输出截断"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(0, 100000)
        self.limit_spin.setSingleStep(500)
        self.limit_spin.setValue(settings.log_output_limit)
        self.limit_spin.setSuffix(" 字符")
        self.limit_spin.valueChanged.connect(self._on_limit_changed)
        row.addWidget(self.limit_spin)
        row.addStretch(1)
        layout.addLayout(row)

        self.log_hint = QLabel("")
        self.log_hint.setObjectName("card_subtitle")
        self.log_hint.setWordWrap(True)
        layout.addWidget(self.log_hint)
        self._refresh_hint()
        return card

    def _on_level_changed(self, level: str) -> None:
        set_log_level(level)
        logger.info("设置页切换日志级别：%s", level)
        self._refresh_hint()

    def _on_command_toggled(self, checked: bool) -> None:
        settings.log_commands = checked
        logger.info("命令日志开关：%s", "开" if checked else "关")
        self._refresh_hint()

    def _on_limit_changed(self, value: int) -> None:
        settings.log_output_limit = value
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        limit = settings.log_output_limit
        limit_text = "不截断" if limit == 0 else f"{limit} 字符（DEBUG 级别输出全文）"
        self.log_hint.setText(
            f"当前级别：{current_level_name()}  ·  命令日志：{'开' if settings.log_commands else '关'}  ·  "
            f"输出截断：{limit_text}\n"
            f"日志文件：{settings.data_dir / 'videosearch.log'}（文件级别 {settings.log_file_level}，保留全量）\n"
            "命令行开关：--log-level DEBUG  ·  环境变量：VIDEO_SEARCH_LOG_LEVEL=DEBUG"
        )