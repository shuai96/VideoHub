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
