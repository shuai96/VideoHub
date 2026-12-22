"""资源管线测试：合集展开、解析编排、整合信任合集、搜索全维度。

回归核心 bug：合集页此前被当成单条无集数资源而丢弃，剧集列表恒为空。
"""
import json

import pytest

from core.command import CommandResult
from core.models import ParsedResource, Platform, ResultCategory, SearchResult


def _flat_playlist_json(title="某剧 全一季", count=3):
    return json.dumps({
        "_type": "playlist", "title": title, "playlist_count": count,
        "entries": [
            {"_type": "url", "ie_key": "BiliBili",
             "url": f"https://www.bilibili.com/video/BV1xx?p={i}"}
            for i in range(1, count + 1)
        ],
    }, ensure_ascii=False)


def test_playlist_expands_url_parts_into_episodes(monkeypatch):
    from core.parser import playlist_parser as pp

    def fake_run(cmd, *, timeout, label, cwd=None):
        return CommandResult(cmd=list(cmd), returncode=0,
                             stdout=_flat_playlist_json(), elapsed=0.1)

    monkeypatch.setattr(pp, "run_command", fake_run)
    entries = pp.PlaylistParser().parse_playlist("https://www.bilibili.com/video/BV1xx")
    assert [e.episode for e in entries] == [1, 2, 3]
    assert all(e.playable for e in entries)
    assert all(e.raw.get("from_playlist") for e in entries)
    # 标题为空时用合集标题补全，含剧名便于整合阶段识别。
    assert "某剧" in entries[0].title
    assert "第01集" in entries[0].title


def test_playlist_expansion_prefers_title_episode(monkeypatch):
    from core.parser import playlist_parser as pp

    payload = json.dumps({
        "_type": "playlist", "title": "某剧", "playlist_count": 2,
        "entries": [
            {"title": "某剧 第05集", "url": "https://www.bilibili.com/video/BV1?p=1"},
            {"title": "", "url": "https://www.bilibili.com/video/BV1?p=2"},
        ],
    }, ensure_ascii=False)
    monkeypatch.setattr(pp, "run_command",
                        lambda cmd, **kw: CommandResult(cmd=list(cmd), returncode=0, stdout=payload))
    entries = pp.PlaylistParser().parse_playlist("https://www.bilibili.com/video/BV1")
    assert [e.episode for e in entries] == [5, 2]


def test_parse_resources_expands_collections(monkeypatch):
    from core.parser import resource_parser as rp
    from core.parser.playlist_parser import PlaylistParser
    from core.parser.ytdlp_parser import YTDLPParser

    collection = "https://www.bilibili.com/video/BVcoll"
    single = "https://www.bilibili.com/video/BVsingle"

    def fake_parse(self, url, default_season=None):
        if url == collection:
            return ParsedResource(url=url, raw={"is_playlist": True})
        return ParsedResource(url=url, title="某剧 第01集", episode=1, season=1, playable=True)

    def fake_playlist(self, url, default_season=None):
        return [ParsedResource(url=f"{collection}?p={i}", title=f"某剧 第{i:02d}集",
                               episode=i, season=1, playable=True, raw={"from_playlist": True})
                for i in (1, 2)]

    monkeypatch.setattr(YTDLPParser, "parse", fake_parse)
    monkeypatch.setattr(PlaylistParser, "parse_playlist", fake_playlist)
    out = rp.parse_resources([collection, single])
    # 合集展开为 2 集 + 单页 1 集 = 3 条；合集整体资源被替换。
    assert len(out) == 3
    assert all(not r.raw.get("is_playlist") for r in out)
    assert {r.episode for r in out} == {1, 2}


def test_build_work_trusts_playlist_resources():
    from core.episodes.episode_service import EpisodeService

    resources = [
        # 合集展开资源：标题不含剧名，但来自相关目标，应被信任。
        ParsedResource(url="p1", title="第01集", episode=1, season=1,
                       playable=True, raw={"from_playlist": True}),
        # 干扰项：非合集来源且剧名不符，应被过滤。
        ParsedResource(url="bad", title="夜行法医 第3集", episode=3, season=1, playable=True),
        ParsedResource(url="unverified", title="不死法医 第02集", episode=2,
                       season=1, playable=False),
        # 未通过 yt-dlp 验证的页面不能进入详情页或播放线路。
        ParsedResource(url="unverified", title="不死法医 第02集", episode=2,
                       season=1, playable=False),
    ]
    work = EpisodeService("不死法医").build_work([], resources)
    assert set(work.episodes) == {(1, 1)}


def test_search_keeps_work_dimension_for_metadata(monkeypatch):
    from core.search import search_service as ss

    work = SearchResult(title="某剧 剧情介绍（1-22全集）", url="https://www.tvmao.com/drama/x",
                        category=ResultCategory.WORK, platform=Platform.OTHER)
    video = SearchResult(title="某剧 第01集", url="https://www.bilibili.com/video/BV1",
                         category=ResultCategory.RESOURCE, platform=Platform.BILIBILI)

    monkeypatch.setattr(ss.DDGRProvider, "search",
                        lambda self, q: (_ for _ in ()).throw(ss.DDGRUnavailableError("down")))
    monkeypatch.setattr(ss.BingProvider, "search", lambda self, q: [work, video])
    results = ss.SearchService().search("某剧")
    cats = {r.category for r in results}
    assert ResultCategory.WORK in cats  # 作品维度保留，供预期集数识别
    assert ResultCategory.RESOURCE in cats
    from core.episodes.episode_service import EpisodeService
    assert EpisodeService("某剧").infer_expected_episodes(results) == 22