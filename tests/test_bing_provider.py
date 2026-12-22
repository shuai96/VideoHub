"""Bing 降级搜索错误处理测试。"""
from core.search.bing_provider import BingProvider


def test_bing_returns_empty_when_proxy_url_is_invalid(monkeypatch):
    def fail_request(*args, **kwargs):
        raise ValueError("Unknown scheme for proxy URL 'socks://127.0.0.1:7897'")

    monkeypatch.setattr("core.search.bing_provider.httpx.get", fail_request)

    assert BingProvider().search("ubuntu 教程视频") == []


def test_bing_normalizes_socks_proxy_scheme_before_request(monkeypatch):
    import core.search.bing_provider as module

    monkeypatch.setenv("ALL_PROXY", "socks://127.0.0.1:7897")
    monkeypatch.setenv("all_proxy", "socks://127.0.0.1:7897")

    class EmptyResponse:
        status_code = 200
        text = ""

        def raise_for_status(self):
            pass

    def fake_get(*args, **kwargs):
        assert __import__("os").environ["ALL_PROXY"] == "socks5://127.0.0.1:7897"
        return EmptyResponse()

    monkeypatch.setattr(module.httpx, "get", fake_get)
    assert BingProvider().search("测试") == []
