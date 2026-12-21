"""搜索分类、整合、完整度、演示数据测试。"""
import json
from pathlib import Path

from core.demo_data import build_work_for_title
from core.episodes.episode_service import EpisodeService
from core.models import ParsedResource, Platform, ResultCategory
from core.search.ddgr_provider import DDGRProvider, classify_result

FIXTURE = Path(__file__).parent / "fixtures" / "ddgr_forever.json"


def _results():
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return DDGRProvider()._parse_output(json.dumps(data, ensure_ascii=False))


def test_ddgr_command_has_noua():
    assert "--noua" in DDGRProvider()._build_command("不死法医")


def test_classify():
    assert classify_result("不死法医 TMDB", "https://www.themoviedb.org/tv/1")[0] == ResultCategory.WORK
    assert classify_result("不死法医 全22集", "https://www.bilibili.com/video/BV1")[0] == ResultCategory.COLLECTION


def test_integration_filter_sort_aggregate():
    results = _results()
    resources = [
        ParsedResource(url="b22", title="不死法医 第22集", platform=Platform.BILIBILI, season=1, episode=22, playable=True),
        ParsedResource(url="q22", title="不死法医 大结局22", platform=Platform.TENCENT, season=1, episode=22, playable=True),
        ParsedResource(url="b1", title="不死法医 第1集", platform=Platform.BILIBILI, season=1, episode=1, playable=True),
        ParsedResource(url="bad", title="夜行法医 第3集", platform=Platform.IQIYI, season=1, episode=3, playable=True),
    ]
    svc = EpisodeService("不死法医", aliases=["Forever", "不朽法医"])
    work = svc.build_work(results, resources)
    assert [e.number for e in work.sorted_episodes()] == [1, 22]
    assert work.expected_episodes == 22
    assert [e for e in work.sorted_episodes() if e.number == 22][0].playable_count == 2


def test_completeness():
    work = build_work_for_title("不死法医")
    rep = EpisodeService("不死法医").completeness(work)
    assert rep.expected == 22 and rep.found == 22 and rep.missing == 0
    assert 0 < rep.playable < 22
