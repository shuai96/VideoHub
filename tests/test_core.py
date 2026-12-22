"""搜索分类、真实资源整合与完整度测试。"""
from core.episodes.episode_service import EpisodeService
from core.models import ParsedResource, Platform, ResultCategory
from core.search.ddgr_provider import DDGRProvider, classify_result


def test_ddgr_command_has_noua():
    assert "--noua" in DDGRProvider()._build_command("不死法医")


def test_classify():
    assert classify_result("不死法医 TMDB", "https://www.themoviedb.org/tv/1")[0] == ResultCategory.WORK
    assert classify_result("不死法医 全22集", "https://www.bilibili.com/video/BV1")[0] == ResultCategory.COLLECTION


def test_integration_filter_sort_aggregate():
    resources = [
        ParsedResource(url="b22", title="不死法医 第22集", platform=Platform.BILIBILI, season=1, episode=22, playable=True),
        ParsedResource(url="q22", title="不死法医 大结局22", platform=Platform.TENCENT, season=1, episode=22, playable=True),
        ParsedResource(url="b1", title="不死法医 第1集", platform=Platform.BILIBILI, season=1, episode=1, playable=True),
        ParsedResource(url="bad", title="夜行法医 第3集", platform=Platform.IQIYI, season=1, episode=3, playable=True),
    ]
    svc = EpisodeService("不死法医", aliases=["Forever", "不朽法医"])
    work = svc.build_work([], resources)
    assert [e.number for e in work.sorted_episodes()] == [1, 22]
    assert work.expected_episodes is None
    assert work.episodes[(1, 22)].playable_count == 2


def test_empty_results_do_not_create_episodes():
    work = EpisodeService("不存在的作品").build_work([], [])
    report = EpisodeService("不存在的作品").completeness(work)
    assert work.episodes == {}
    assert report.expected is None
    assert report.found == report.playable == report.missing == 0
