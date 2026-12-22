"""搜索结果视频页面候选筛选测试。"""
from core.models import Platform, ResultCategory, SearchResult
from core.search.search_service import SearchService


class FakeParser:
    def __init__(self):
        self.called = False

    def parse_many(self, urls):
        self.called = True
        raise AssertionError("搜索阶段不应强制解析媒体直链")


def _result(url, category=ResultCategory.RESOURCE):
    return SearchResult(
        title=url, url=url, category=category, platform=Platform.BILIBILI,
    )


def test_filter_playable_keeps_video_pages_without_direct_media_url():
    page = "https://www.bilibili.com/video/BV123"
    collection = "https://www.bilibili.com/list/123"
    parser = FakeParser()
    service = SearchService(parser=parser)

    results = service.filter_playable([
        _result(page), _result(collection, ResultCategory.COLLECTION),
    ])

    assert [item.url for item in results] == [page, collection]
    assert parser.called is False


def test_filter_playable_drops_non_video_search_pages():
    parser = FakeParser()
    service = SearchService(parser=parser)

    results = service.filter_playable([
        _result("https://example.com/article", ResultCategory.INFO),
        _result("https://example.com/work", ResultCategory.WORK),
    ])

    assert results == []
    assert parser.called is False



def test_episode_query_parameters_are_not_deduplicated():
    from core.search.search_service import _url_key

    first = "https://www.bilibili.com/video/BV123?p=1"
    second = "https://www.bilibili.com/video/BV123?p=2"
    tracked = "https://www.bilibili.com/video/BV123?p=2&spm_id_from=333.999"

    assert _url_key(first) != _url_key(second)
    assert _url_key(second) == _url_key(tracked)
    assert len(SearchService.deduplicate([_result(first), _result(second)])) == 2


def test_query_variants_are_not_limited_to_known_platforms():
    variants = SearchService._query_variants("小大夫")

    assert len(variants) >= 10
    assert any("分集列表" in item for item in variants)
    assert any("播放列表" in item for item in variants)
    assert all("site:" not in item for item in variants)


def test_search_playable_keeps_searching_after_first_playable_result(monkeypatch):
    from core.models import ParsedResource
    from core.search.search_service import SearchService
    import core.parser.resource_parser as resource_parser

    class FakeProvider:
        def __init__(self, prefix):
            self.prefix = prefix
            self.calls = []

        def search(self, query):
            self.calls.append(query)
            index = len(self.calls)
            url = f"https://{self.prefix}.example/episode/{index}"
            return [SearchResult(
                title=f"小大夫 第{index}集", url=url,
                category=ResultCategory.RESOURCE, platform=Platform.OTHER,
            )]

    service = SearchService()
    ddgr = FakeProvider("ddgr")
    bing = FakeProvider("bing")
    google = FakeProvider("google")
    service.ddgr = ddgr
    service.bing = bing
    service.google = google

    def fake_parse(urls, default_season=None, max_workers=None,
                   progress_cb=None, result_cb=None):
        grouped = {}
        for i, url in enumerate(urls):
            entries = [ParsedResource(
                url=url, title="小大夫", episode=i + 1, playable=True
            )]
            grouped[url] = entries
            if result_cb:
                result_cb(url, entries)
            if progress_cb:
                progress_cb(i + 1, len(urls))
        return grouped

    monkeypatch.setattr(resource_parser, "parse_resources_grouped", fake_parse)

    outcome = service.search_playable("小大夫")

    expected_queries = SearchService._query_variants("小大夫")
    assert sorted(ddgr.calls) == sorted(expected_queries)
    assert sorted(bing.calls) == sorted(expected_queries)
    assert sorted(google.calls) == sorted(expected_queries)
    assert len(outcome.playable) == len(expected_queries) * 3
