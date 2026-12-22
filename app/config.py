"""应用集中配置（pydantic-settings）。

配置项可由 ``VIDEO_SEARCH_`` 前缀的环境变量以及当前工作目录中的
``.env`` 文件提供；未覆盖时使用字段默认值。外部命令路径也属于可配置
项，默认值适用于常见本地环境，部署时可由环境配置覆盖。

模块导入时创建全局 ``settings`` 实例，并确保数据目录及数据库父目录
存在；后续模块共享该实例及其运行时配置。
"""
from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """定义各子系统共用的配置项、默认值和字段值约束。"""

    model_config = SettingsConfigDict(
        env_prefix="VIDEO_SEARCH_", env_file=".env",
        env_file_encoding="utf-8", extra="ignore",
    )

    data_dir: Path = Field(default=PROJECT_ROOT / "data")
    db_path: Path = Field(default=PROJECT_ROOT / "data" / "videosearch.db")

    # 搜索：ddgr 必须带 --noua（禁用自动更新 User-Agent）
    ddgr_path: str = Field(default="ddgr")
    ddgr_extra_args: str = Field(default="--noua")
    ddgr_enabled: bool = Field(default=True)
    bing_enabled: bool = Field(default=True)
    google_enabled: bool = Field(default=True)
    baidu_enabled: bool = Field(default=True)
    search_timeout: int = Field(default=30, ge=5)
    search_max_results: int = Field(default=20, ge=1, le=100)
    fallback_search_enabled: bool = Field(default=True)
    # 可播放验证循环：最多探测的视频候选条数（资讯/作品不计数）
    search_max_candidates: int = Field(default=600, ge=1, le=2000)

    # Query Planner：规则模式始终可用，LLM 仅作为可选查询扩展器。
    query_llm_enabled: bool = Field(default=False)
    query_llm_base_url: str = Field(default="https://api.openai.com/v1")
    query_llm_model: str = Field(default="gpt-4o-mini")
    query_llm_timeout: int = Field(default=15, ge=3, le=90)

    # 无头浏览器（Google 会话与动态页面采集共用）：留空自动探测系统 Chrome/Chromium/Edge。
    chrome_path: str = Field(default="")
    google_browser_fallback: bool = Field(default=True)
    google_browser_concurrency: int = Field(default=2, ge=1, le=8)
    google_max_resolve_links: int = Field(default=4, ge=1, le=10)
    browser_timeout: int = Field(default=20, ge=5, le=90)

    # 合规页面采集：默认关闭，启用后仍必须遵守 robots 和域名速率限制。
    crawler_enabled: bool = Field(default=False)
    crawler_max_pages: int = Field(default=30, ge=1, le=100)
    crawler_timeout: int = Field(default=12, ge=3, le=60)

    # 可选影视元数据 Provider。
    metadata_enabled: bool = Field(default=True)
    metadata_timeout: int = Field(default=12, ge=3, le=60)

    # 解析：优先 venv 内的 yt-dlp（通常比系统版新，提取器修复更全）
    ytdlp_path: str = Field(default_factory=lambda: (
        str(PROJECT_ROOT / ".venv" / "bin" / "yt-dlp")
        if (PROJECT_ROOT / ".venv" / "bin" / "yt-dlp").exists() else "yt-dlp"
    ))
    parse_timeout: int = Field(default=60, ge=10)
    max_parse_workers: int = Field(default=4, ge=1, le=16)

    # 播放
    mpv_path: str = Field(default="mpv")
    default_volume: int = Field(default=80, ge=0, le=100)
    default_speed: float = Field(default=1.0, ge=0.5, le=2.0)

    # UI
    window_width: int = Field(default=1440)
    window_height: int = Field(default=900)

    # 日志：级别开关（CLI --log-level / 环境变量 VIDEO_SEARCH_LOG_LEVEL / 设置页）
    log_level: str = Field(default="INFO")
    log_commands: bool = Field(default=True)      # 是否打印每次执行的命令与结果
    log_output_limit: int = Field(default=2000, ge=0)  # INFO 级别输出截断长度，0=不截断
    log_file_enabled: bool = Field(default=True)
    log_file_level: str = Field(default="DEBUG")  # 文件保留全量，便于事后排查

    def ensure_dirs(self) -> None:
        """创建数据目录和数据库文件的父目录；已存在时不报错。"""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


# 统一实例在导入配置模块时构造，因此目录准备发生在使用 settings 之前。
settings = Settings()
settings.ensure_dirs()
