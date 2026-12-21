"""设置页：搜索/解析/播放/数据/系统 五个区域。"""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from app.config import settings


class SettingsPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("settings_page")
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 36)
        root.setSpacing(16)

        title = QLabel("设置")
        title.setObjectName("page_title")
        root.addWidget(title)

        sections = [
            ("搜索设置", f"搜索引擎：ddgr（主源）+ Bing（降级）\n超时：{settings.search_timeout}s  ·  结果数量：{settings.search_max_results}"),
            ("视频解析", f"yt-dlp：{settings.ytdlp_path}\n解析超时：{settings.parse_timeout}s  ·  并发：{settings.max_parse_workers}"),
            ("播放设置", f"MPV：{settings.mpv_path}\n默认音量：{settings.default_volume}  ·  播放速度：{settings.default_speed}x"),
            ("数据管理", f"数据库：{settings.db_path}\n搜索历史、观看历史、收藏记录均存于本地 SQLite"),
            ("系统设置", "主题：深色影视风格  ·  默认窗口：1440 × 900\n日志：data/videosearch.log"),
        ]
        for name, desc in sections:
            card = QFrame()
            card.setObjectName("card")
            layout = QVBoxLayout(card)
            t = QLabel(name)
            t.setObjectName("section_title")
            d = QLabel(desc)
            d.setObjectName("card_subtitle")
            d.setWordWrap(True)
            layout.addWidget(t)
            layout.addWidget(d)
            root.addWidget(card)
        root.addStretch(1)
