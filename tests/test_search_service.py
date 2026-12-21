"""搜索结果可播放性过滤测试。"""
from core.models import (
    MediaFormat, ParsedResource, Platform, ResultCategory, SearchResult,
)
from core.search.search_service import SearchService


class FakeParser:
    def __init__(self, playable_urls):
        self.playable_urls = set(playable_urls)
        self.received = []

    def parse_many(self, urls):
        self.received = list(urls)
        return [
            ParsedResource(
                url=url,
                playable=url in self.playable_urls,
                formats=[MediaFormat(format_id="test", url="https://cdn.example/video.mp4")]
                if url in self.playable_urls else [],
            )
            for url in urls
        ]


def _result(url, category=ResultCategory.RESOURCE):
    return SearchResult(
        title=url, url=url, category=category, platform=Platform.BILIBILI,
    )


def test_filter_playable_keeps_only_results_with_media_url():
    playable = "https://www.bilibili.com/video/BV123"
    unavailable = "https://www.bilibili.com/video/BV456"
    parser = FakeParser([playable])
    service = SearchService(parser=parser)

    results = service.filter_playable([_result(playable), _result(unavailable)])

    assert [item.url for item in results] == [playable]
    assert parser.received == [playable, unavailable]


def test_filter_playable_drops_non_video_search_pages():
    parser = FakeParser([])
    service = SearchService(parser=parser)

    results = service.filter_playable([
        _result("https://example.com/article", ResultCategory.INFO),
        _result("https://example.com/work", ResultCategory.WORK),
    ])

    assert results == []
    assert parser.received == []
