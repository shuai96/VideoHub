"""Playwright crawler 的无浏览器依赖测试。"""
import pytest


def test_playwright_crawler_reports_optional_dependency(monkeypatch):
    import builtins
    from core.crawler.playwright_crawler import PlaywrightCrawler

    real_import = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.startswith("playwright"):
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    with pytest.raises(RuntimeError, match="Playwright"):
        import asyncio
        asyncio.run(PlaywrightCrawler().crawl_many(["https://example.com"]))
