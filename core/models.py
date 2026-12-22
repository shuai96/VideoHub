"""领域模型（纯 dataclass，不依赖 ORM）。

数据分层（严格区分）：
- Work 影视作品：抽象的剧集本身，如《不死法医》。
- SearchResult 搜索结果：网页线索，不等于可播放资源。
- ParsedResource 视频资源：yt-dlp 解析出的某个页面，playable 仅当拿到直链。
- Episode 剧集：某一集，聚合多个平台的资源。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ResultCategory(str, Enum):
    WORK = "work"              # 影视作品条目
    RESOURCE = "resource"      # 视频网站单集页
    COLLECTION = "collection"  # 合集/播放列表
    INFO = "info"              # 资讯/解说


class Platform(str, Enum):
    BILIBILI = "bilibili"
    YOUTUBE = "youtube"
    TENCENT = "tencent"
    IQIYI = "iqiyi"
    YOUKU = "youku"
    MGTV = "mgtv"
    CCTV = "cctv"
    SOGOU = "sogou"
    BAIDU = "baidu"
    OTHER = "other"

    @property
    def label(self) -> str:
        return {
            Platform.BILIBILI: "哔哩哔哩", Platform.YOUTUBE: "YouTube",
            Platform.TENCENT: "腾讯视频", Platform.IQIYI: "爱奇艺",
            Platform.YOUKU: "优酷", Platform.MGTV: "芒果TV",
            Platform.CCTV: "央视网", Platform.SOGOU: "搜狗视频",
            Platform.BAIDU: "百度", Platform.OTHER: "其他",
        }[self]


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    source: str = ""
    category: ResultCategory = ResultCategory.INFO
    platform: Platform = Platform.OTHER
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class MediaFormat:
    format_id: str
    ext: str = ""
    resolution: str = ""
    url: str = ""
    protocol: str = ""
    filesize: int | None = None


@dataclass
class ParsedResource:
    """yt-dlp 解析结果。playable 仅当实际拿到可用直链。"""
    url: str
    title: str = ""
    platform: Platform = Platform.OTHER
    duration: int = 0
    description: str = ""
    thumbnail: str = ""
    uploader: str = ""
    season: int | None = None
    episode: int | None = None
    formats: list[MediaFormat] = field(default_factory=list)
    playable: bool = False
    error: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def best_url(self) -> str:
        if not self.formats:
            return ""
        for f in self.formats:
            if f.url and "http" in (f.protocol or ""):
                return f.url
        return self.formats[0].url


@dataclass
class Episode:
    season: int
    number: int
    title: str = ""
    resources: list[ParsedResource] = field(default_factory=list)

    @property
    def playable_count(self) -> int:
        return sum(1 for r in self.resources if r.playable)

    @property
    def is_playable(self) -> bool:
        return self.playable_count > 0

    @property
    def total_duration(self) -> int:
        return max((r.duration for r in self.resources), default=0)

    def add_resource(self, resource: ParsedResource) -> None:
        if any(r.url == resource.url for r in self.resources):
            return
        self.resources.append(resource)


@dataclass
class Work:
    title: str
    original_title: str = ""
    year: int | None = None
    region: str = ""
    genre: list[str] = field(default_factory=list)
    seasons: int | None = None
    expected_episodes: int | None = None
    synopsis: str = ""
    # 元数据字段独立于播放资源；没有可靠来源时保持空值。
    poster_url: str = ""
    backdrop_url: str = ""
    director: str = ""
    cast: list[str] = field(default_factory=list)
    media_type: str = ""
    metadata_provider: str = ""
    episodes: dict[tuple[int, int], Episode] = field(default_factory=dict)

    def add_episode(self, episode: Episode) -> None:
        key = (episode.season, episode.number)
        if key not in self.episodes:
            self.episodes[key] = episode
        else:
            for r in episode.resources:
                self.episodes[key].add_resource(r)

    def sorted_episodes(self) -> list[Episode]:
        return sorted(self.episodes.values(), key=lambda e: (e.season, e.number))

    def season_numbers(self) -> list[int]:
        """实际解析到的季号，不假定存在第 1 季。"""
        return sorted({e.season for e in self.episodes.values()})

    @property
    def first_season(self) -> int | None:
        numbers = self.season_numbers()
        return numbers[0] if numbers else None


@dataclass
class CompletenessReport:
    expected: int | None
    found: int
    missing: int
    playable: int
    missing_numbers: list[int] = field(default_factory=list)
    season: int = 1
