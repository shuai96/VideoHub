from core.models import ResultCategory
from core.search.baidu_provider import BaiduProvider


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {
            "references": [
                {"title": "示例剧 第1集", "url": "https://www.bilibili.com/video/BV123",
                 "snippet": "完整视频", "type": "video"},
                {"title": "无效项", "url": "javascript:void(0)"},
                {"title": "重复链接", "url": "https://www.bilibili.com/video/BV123"},
            ]
        }


def test_baidu_provider_parses_and_deduplicates_references(monkeypatch):
    import core.search.baidu_provider as module
    calls = {}

    def fake_post(url, **kwargs):
        calls["url"] = url
        calls.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(module.httpx, "post", fake_post)
    provider = BaiduProvider(api_key="test-key")
    results = provider.search("示例剧")

    assert len(results) == 1
    assert results[0].source == "baidu"
    assert results[0].category == ResultCategory.RESOURCE
    assert calls["headers"]["Authorization"] == "Bearer test-key"
    assert calls["json"]["resource_type_filter"] == [
        {"type": "web", "top_k": 20}, {"type": "video", "top_k": 10}
    ]


def test_baidu_provider_without_key_skips_network(monkeypatch):
    import core.search.baidu_provider as module

    def fail(*args, **kwargs):
        raise AssertionError("未配置密钥时不应发起网络请求")

    monkeypatch.setattr(module.httpx, "post", fail)
    assert BaiduProvider(api_key="").search("示例剧") == []
