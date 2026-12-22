"""VideoHub 核心领域模型：以纯 dataclass 承载搜索、解析和播放数据。

数据分层（严格区分）：
- Work 影视作品：抽象的剧集本身，如《不死法医》。
- SearchResult 搜索结果：网页线索，不等于可播放资源。
- ParsedResource 视频资源：yt-dlp 解析出的某个页面，playable 仅当拿到直链。
- Episode 剧集：某一集，聚合多个平台的资源。

这些类型只定义数据形状和少量派生属性，不负责网络请求、解析或持久化；
字段默认值用于表示信息尚未获知，不应被解释为已确认的业务事实。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ResultCategory(str, Enum):
    """搜索结果在整合流程中的用途分类；网页本身不因此自动变为可播放。"""

    WORK = "work"              # 影视作品条目
    RESOURCE = "resource"      # 视频网站单集页
    COLLECTION = "collection"  # 合集/播放列表
    INFO = "info"              # 资讯/解说


class Platform(str, Enum):
    """识别到的内容平台；无法匹配时归入 OTHER。"""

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
        """返回界面展示用的平台名称。"""
        return {
            Platform.BILIBILI: "哔哩哔哩", Platform.YOUTUBE: "YouTube",
            Platform.TENCENT: "腾讯视频", Platform.IQIYI: "爱奇艺",
            Platform.YOUKU: "优酷", Platform.MGTV: "芒果TV",
            Platform.CCTV: "央视网", Platform.SOGOU: "搜狗视频",
            Platform.BAIDU: "百度", Platform.OTHER: "其他",
        }[self]


@dataclass
class SearchResult:
    """搜索引擎返回的网页线索，保留来源原始字段以供后续诊断。"""

    title: str
    url: str
    snippet: str = ""
    source: str = ""
    category: ResultCategory = ResultCategory.INFO
    platform: Platform = Platform.OTHER
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class MediaFormat:
    """单个媒体格式描述；URL 可能为空，具体可用性由解析器和播放器判定。"""

    format_id: str
    ext: str = ""
    resolution: str = ""
    url: str = ""
    protocol: str = ""
    filesize: int | None = None


@dataclass
class ParsedResource:
    """视频页面解析结果；保存页面元数据、格式候选和解析阶段状态。

    ``playable`` 是上游解析器给出的页面可交由播放器尝试的标记，
    不代表每个格式地址都已单独探测成功；``best_url`` 仅提供格式列表中的候选。
    """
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
        """优先返回协议标记含 HTTP 的格式地址，否则回退到首个格式地址。"""
        if not self.formats:
            return ""
        for f in self.formats:
            if f.url and "http" in (f.protocol or ""):
                return f.url
        return self.formats[0].url


@dataclass
class Episode:
    """按季号和集号聚合的剧集条目，可包含来自多个平台的资源。"""

    season: int
    number: int
    title: str = ""
    resources: list[ParsedResource] = field(default_factory=list)

    @property
    def playable_count(self) -> int:
        """统计被标记为可播放的线路数，而非探测播放器当前是否正在播放。"""
        return sum(1 for r in self.resources if r.playable)

    @property
    def is_playable(self) -> bool:
        return self.playable_count > 0

    @property
    def total_duration(self) -> int:
        return max((r.duration for r in self.resources), default=0)

    def add_resource(self, resource: ParsedResource) -> None:
        """按源页面 URL 去重；同一页面不会在同一集的线路中重复出现。"""
        if any(r.url == resource.url for r in self.resources):
            return
        self.resources.append(resource)


@dataclass
class Work:
    """影视作品及其元数据、按 (季, 集) 键索引的剧集集合。"""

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
        """插入新剧集，或将同键剧集的资源并入现有条目。"""
        key = (episode.season, episode.number)
        if key not in self.episodes:
            self.episodes[key] = episode
        else:
            for r in episode.resources:
                self.episodes[key].add_resource(r)

    def sorted_episodes(self) -> list[Episode]:
        """按季号、集号排序，避免依赖字典插入顺序。"""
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
    """单季剧集完整度快照；missing_numbers 只在有可信预期集数时计算。"""

    expected: int | None
    found: int
    missing: int
    playable: int
    missing_numbers: list[int] = field(default_factory=list)
    season: int = 1
