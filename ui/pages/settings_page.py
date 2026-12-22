"""设置页：搜索/解析/播放/数据/系统 五个区域 + 日志级别开关。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QSettings

import logging

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from app.bootstrap import LOG_LEVEL_CHOICES, current_level_name, set_log_level
from app.config import settings
from app.secrets import (
    get_baidu_api_key, set_baidu_api_key,
    get_query_llm_api_key, set_query_llm_api_key,
    get_tmdb_access_token, set_tmdb_access_token,
)

logger = logging.getLogger(__name__)


class SettingsPage(QWidget):
    """集中展示工具配置、密钥凭据和日志选项的可滚动设置页。"""

    def __init__(self, parent=None) -> None:
        """构建静态配置摘要及各可编辑设置卡片。"""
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
            ("搜索设置", f"搜索引擎：ddgr + Bing + Google + 百度千帆（配置 Key 后启用）\n超时：{settings.search_timeout}s  ·  结果数量：{settings.search_max_results}"),
            ("视频解析", f"yt-dlp：{settings.ytdlp_path}\n解析超时：{settings.parse_timeout}s  ·  并发：{settings.max_parse_workers}"),
            ("播放设置", f"后端：libmpv → Linux MPV IPC → libVLC → 系统默认应用\nMPV：{settings.mpv_path}  ·  默认音量：{settings.default_volume}  ·  播放速度：{settings.default_speed}x\nlibVLC 需安装 VLC 运行库和 requirements-optional.txt 中的 python-vlc。"),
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

        root.addWidget(self._build_provider_card())
        root.addWidget(self._build_baidu_card())
        root.addWidget(self._build_query_planner_card())
        root.addWidget(self._build_metadata_card())
        root.addWidget(self._build_log_card())
        root.addStretch(1)


    def _build_provider_card(self) -> QFrame:
        """搜索源独立开关；单个 Provider 失败不影响其他来源。"""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        title = QLabel("搜索源管理")
        title.setObjectName("section_title")
        layout.addWidget(title)
        self._prefs = QSettings("VideoHub", "VideoHub")
        self.provider_checks = {}
        for key, label in (("ddgr_enabled", "ddgr"), ("bing_enabled", "Bing"),
                           ("google_enabled", "Google"), ("baidu_enabled", "百度千帆（需配置 Key）")):
            check = QCheckBox(label)
            enabled = self._prefs.value(f"providers/{key}", getattr(settings, key), type=bool)
            setattr(settings, key, enabled)
            check.setChecked(enabled)
            check.toggled.connect(lambda value, k=key: self._set_provider_enabled(k, value))
            layout.addWidget(check)
            self.provider_checks[key] = check
        return card

    def _set_provider_enabled(self, key: str, enabled: bool) -> None:
        """同步更新进程内搜索源开关及对应的用户级设置值。"""
        setattr(settings, key, bool(enabled))
        self._prefs.setValue(f"providers/{key}", bool(enabled))

    def _build_baidu_card(self) -> QFrame:
        """创建百度千帆 API Key 输入、保存按钮和配置状态说明。"""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setSpacing(10)

        title = QLabel("百度搜索（千帆 API）")
        title.setObjectName("section_title")
        layout.addWidget(title)

        desc = QLabel("填写百度千帆 API Key。密钥通过系统密钥环保存，不写入项目配置文件或 Git。留空并保存可清除密钥。")
        desc.setObjectName("card_subtitle")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        row = QHBoxLayout()
        self.baidu_key_input = QLineEdit()
        self.baidu_key_input.setObjectName("baidu_api_key_input")
        self.baidu_key_input.setEchoMode(QLineEdit.Password)
        self.baidu_key_input.setPlaceholderText("百度千帆 API Key")
        self.baidu_key_input.setText(get_baidu_api_key())
        row.addWidget(self.baidu_key_input, 1)

        save_btn = QPushButton("保存密钥")
        save_btn.setObjectName("baidu_api_key_save")
        save_btn.clicked.connect(self._save_baidu_key)
        row.addWidget(save_btn)
        layout.addLayout(row)

        self.baidu_key_status = QLabel(
            "已配置：搜索时启用百度" if self.baidu_key_input.text().strip()
            else "未配置：百度搜索暂不参与，其他搜索源不受影响"
        )
        self.baidu_key_status.setObjectName("card_subtitle")
        self.baidu_key_status.setWordWrap(True)
        layout.addWidget(self.baidu_key_status)
        return card

    def _save_baidu_key(self) -> None:
        """将输入的百度 Key 交给密钥存储层，并更新页面反馈。"""
        try:
            set_baidu_api_key(self.baidu_key_input.text())
            configured = bool(self.baidu_key_input.text().strip())
            self.baidu_key_status.setText(
                "密钥已保存，下一次搜索将启用百度。" if configured
                else "密钥已清除，百度搜索暂不参与。"
            )
            logger.info("百度千帆 API Key 已更新（密钥内容不记录日志）")
        except Exception as exc:
            self.baidu_key_status.setText(f"保存失败：系统密钥环不可用（{exc}）")
            logger.exception("保存百度 API Key 失败")

    def _build_query_planner_card(self) -> QFrame:
        """配置可选 LLM Query Planner 和合规静态爬虫。"""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        title = QLabel("智能关键词优化与公开页面采集")
        title.setObjectName("section_title")
        layout.addWidget(title)
        self.query_llm_check = QCheckBox("启用 LLM Query Planner（未配置时自动使用规则模式）")
        self.query_llm_check.setChecked(self._prefs.value(
            "query_llm_enabled", settings.query_llm_enabled, type=bool
        ))
        settings.query_llm_enabled = self.query_llm_check.isChecked()
        self.query_llm_check.toggled.connect(self._set_query_llm_enabled)
        layout.addWidget(self.query_llm_check)
        self.query_llm_url = QLineEdit(self._prefs.value("query_llm_base_url", settings.query_llm_base_url))
        settings.query_llm_base_url = self.query_llm_url.text()
        self.query_llm_url.setPlaceholderText("OpenAI 兼容 API Base URL")
        layout.addWidget(self.query_llm_url)
        self.query_llm_model = QLineEdit(self._prefs.value("query_llm_model", settings.query_llm_model))
        settings.query_llm_model = self.query_llm_model.text()
        self.query_llm_model.setPlaceholderText("模型名称，例如 gpt-4o-mini")
        layout.addWidget(self.query_llm_model)
        self.query_llm_key = QLineEdit()
        self.query_llm_key.setEchoMode(QLineEdit.Password)
        self.query_llm_key.setPlaceholderText("可选模型 API Key（保存在系统密钥环）")
        layout.addWidget(self.query_llm_key)
        save_llm = QPushButton("保存模型设置")
        save_llm.setObjectName("control_button")
        save_llm.clicked.connect(self._save_query_planner)
        layout.addWidget(save_llm, alignment=Qt.AlignLeft)
        self.query_llm_status = QLabel("规则模式无需 API Key；LLM 仅用于扩展检索词，不判断资源是否可播放。")
        self.query_llm_status.setObjectName("card_subtitle")
        self.query_llm_status.setWordWrap(True)
        layout.addWidget(self.query_llm_status)
        self.crawler_check = QCheckBox("启用合规页面采集（静态 HTTP + 无头浏览器动态回退，优先调用系统 Chrome/Chromium）")
        self.crawler_check.setChecked(self._prefs.value(
            "crawler_enabled", settings.crawler_enabled, type=bool
        ))
        settings.crawler_enabled = self.crawler_check.isChecked()
        self.crawler_check.toggled.connect(self._set_crawler_enabled)
        layout.addWidget(self.crawler_check)
        self.crawler_limit = QSpinBox()
        self.crawler_limit.setRange(1, 100)
        self.crawler_limit.setValue(self._prefs.value(
            "crawler_max_pages", settings.crawler_max_pages, type=int
        ))
        settings.crawler_max_pages = self.crawler_limit.value()
        self.crawler_limit.setSuffix(" 个页面 / 次搜索")
        self.crawler_limit.valueChanged.connect(self._set_crawler_limit)
        layout.addWidget(self.crawler_limit)
        return card

    def _set_query_llm_enabled(self, enabled: bool) -> None:
        """保存 Query Planner 开关，并同步应用设置对象。"""
        settings.query_llm_enabled = bool(enabled)
        self._prefs.setValue("query_llm_enabled", bool(enabled))

    def _set_crawler_limit(self, limit: int) -> None:
        """更新页面采集上限及持久化设置。"""
        settings.crawler_max_pages = int(limit)
        self._prefs.setValue("crawler_max_pages", int(limit))

    def _set_crawler_enabled(self, enabled: bool) -> None:
        """更新静态页面采集开关及持久化设置。"""
        settings.crawler_enabled = bool(enabled)
        self._prefs.setValue("crawler_enabled", bool(enabled))

    def _save_query_planner(self) -> None:
        """保存模型地址、模型名和凭据；日志中不打印密钥。"""
        try:
            base_url = self.query_llm_url.text().strip().rstrip("/")
            if not base_url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
                raise ValueError("API Base URL 必须使用 HTTPS（本机回环地址除外）")
            settings.query_llm_base_url = base_url
            settings.query_llm_model = self.query_llm_model.text().strip() or "gpt-4o-mini"
            self._prefs.setValue("query_llm_base_url", settings.query_llm_base_url)
            self._prefs.setValue("query_llm_model", settings.query_llm_model)
            set_query_llm_api_key(self.query_llm_key.text())
            self.query_llm_key.clear()
            self.query_llm_status.setText("模型设置已保存；下一次搜索生效，密钥已交由系统密钥环保管。")
            logger.info("Query Planner 配置已更新（不记录密钥）")
        except Exception as exc:
            self.query_llm_status.setText(f"保存失败：{exc}")
            logger.exception("保存 Query Planner 配置失败")
    def _build_metadata_card(self) -> QFrame:
        """配置 TMDb 元数据读取凭据。"""
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        title = QLabel("影视元数据（TMDb）")
        title.setObjectName("section_title")
        layout.addWidget(title)
        desc = QLabel("配置 TMDb Read Access Token 后，可补充原名、年份、海报、导演、演员和简介。元数据与播放资源分开存储。")
        desc.setObjectName("card_subtitle")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        self.tmdb_token_input = QLineEdit()
        self.tmdb_token_input.setEchoMode(QLineEdit.Password)
        self.tmdb_token_input.setPlaceholderText("TMDb Read Access Token")
        self.tmdb_token_input.setText(get_tmdb_access_token())
        layout.addWidget(self.tmdb_token_input)
        save = QPushButton("保存 TMDb 凭据")
        save.setObjectName("control_button")
        save.clicked.connect(self._save_tmdb_token)
        layout.addWidget(save, alignment=Qt.AlignLeft)
        return card

    def _save_tmdb_token(self) -> None:
        """保存 TMDb Read Access Token；成功后清除输入框内容。"""
        try:
            set_tmdb_access_token(self.tmdb_token_input.text())
            self.tmdb_token_input.clear()
            logger.info("TMDb 凭据已更新（不记录 Token）")
        except Exception:
            logger.exception("保存 TMDb Token 失败")
    def _build_log_card(self) -> QFrame:
        """创建日志级别、命令日志和输出截断长度设置控件。"""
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
        """应用新的日志级别并刷新当前配置摘要。"""
        set_log_level(level)
        logger.info("设置页切换日志级别：%s", level)
        self._refresh_hint()

    def _on_command_toggled(self, checked: bool) -> None:
        """更新命令日志开关并刷新设置摘要。"""
        settings.log_commands = checked
        logger.info("命令日志开关：%s", "开" if checked else "关")
        self._refresh_hint()

    def _on_limit_changed(self, value: int) -> None:
        """更新日志输出截断长度并刷新设置摘要。"""
        settings.log_output_limit = value
        self._refresh_hint()

    def _refresh_hint(self) -> None:
        """按当前配置重新生成日志级别、文件和截断设置说明。"""
        limit = settings.log_output_limit
        limit_text = "不截断" if limit == 0 else f"{limit} 字符（DEBUG 级别输出全文）"
        self.log_hint.setText(
            f"当前级别：{current_level_name()}  ·  命令日志：{'开' if settings.log_commands else '关'}  ·  "
            f"输出截断：{limit_text}\n"
            f"日志文件：{settings.data_dir / 'videosearch.log'}（文件级别 {settings.log_file_level}，保留全量）\n"
            "命令行开关：--log-level DEBUG  ·  环境变量：VIDEO_SEARCH_LOG_LEVEL=DEBUG"
        )