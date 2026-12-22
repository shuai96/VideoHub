"""Bing 降级搜索错误处理测试。"""
from core.search.bing_provider import BingProvider


def test_bing_returns_empty_when_proxy_url_is_invalid(monkeypatch):
    def fail_request(*args, **kwargs):
        raise ValueError("Unknown scheme for proxy URL 'socks://127.0.0.1:7897'")

    monkeypatch.setattr("core.search.bing_provider.httpx.get", fail_request)

    assert BingProvider().search("ubuntu 教程视频") == []
