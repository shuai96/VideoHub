"""HTTP crawler 安全边界单元测试。"""
import pytest

from core.crawler.http_crawler import HTTPCrawler, _MetadataParser, _safe_url


def test_metadata_parser_reads_title_and_open_graph():
    parser = _MetadataParser()
    parser.feed('<html><head><title>Demo</title><meta property="og:title" content="Movie"><meta name="description" content="Synopsis"></head></html>')
    assert "Demo" in parser.title_parts
    assert parser.meta["og:title"] == "Movie"
    assert parser.meta["description"] == "Synopsis"


def test_crawler_rejects_non_http_scheme():
    crawler = HTTPCrawler()
    with pytest.raises(ValueError):
        import asyncio
        asyncio.run(crawler.crawl("file:///etc/passwd"))


def test_safe_url_does_not_log_signed_query_parameters():
    assert _safe_url("https://example.com/watch?id=1&token=secret") == "https://example.com/watch"


def test_crawler_rejects_loopback_host():
    crawler = HTTPCrawler()
    with pytest.raises(ValueError):
        import asyncio
        asyncio.run(crawler._assert_public_host("127.0.0.1"))
