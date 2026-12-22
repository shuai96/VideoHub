from core.models import ResultCategory
from core.search.google_provider import GoogleProvider


class FakeResponse:
    status_code = 200
    text = """
    <div class="MjjYud">
      <a href="/url?q=https%3A%2F%2Fvideo.example.org%2Fwatch%2F123&sa=U">
        <h3>示例剧 第1集 在线观看</h3>
      </a>
    </div>
    <div class="MjjYud">
      <a href="https://www.google.com/preferences"><h3>Google 设置</h3></a>
    </div>
    <div class="MjjYud">
      <a href="https://video.example.org/watch/123"><h3>重复结果</h3></a>
    </div>
    """

    def raise_for_status(self):
        pass


def test_google_provider_extracts_video_candidates_and_deduplicates(monkeypatch):
    import core.search.google_provider as module
    calls = {}

    def fake_get(url, **kwargs):
        calls["url"] = url
        calls.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(module.httpx, "get", fake_get)
    results = GoogleProvider(max_results=10).search("示例剧")

    assert len(results) == 1
    assert results[0].source == "google"
    assert results[0].url == "https://video.example.org/watch/123"
    assert results[0].category == ResultCategory.RESOURCE
    assert calls["params"]["q"] == "示例剧"
    assert calls["follow_redirects"] is True


def test_google_provider_returns_empty_when_google_blocks_or_changes_markup(monkeypatch):
    import core.search.google_provider as module

    class EmptyResponse(FakeResponse):
        text = "<html><body>unusual response</body></html>"

    monkeypatch.setattr(module.httpx, "get", lambda *args, **kwargs: EmptyResponse())
    assert GoogleProvider().search("示例剧") == []


def test_google_parser_handles_nested_markup_and_entities(monkeypatch):
    import core.search.google_provider as module

    class ChangedMarkupResponse(FakeResponse):
        text = """
        <div class="MjjYud">
          <div><a jsname="UWckNb" href="https://video.example.org/series?id=8">
            <div><h3 class="LC20lb">安家 &amp; 完整剧集</h3></div>
          </a></div>
        </div>
        """

    monkeypatch.setattr(module.httpx, "get", lambda *args, **kwargs: ChangedMarkupResponse())
    results = GoogleProvider(max_results=10).search("安家")
    assert len(results) == 1
    assert results[0].url == "https://video.example.org/series?id=8"
    assert results[0].title == "安家 & 完整剧集"


def test_google_parser_skips_consent_page_without_claiming_results(monkeypatch, caplog):
    import logging
    import core.search.google_provider as module

    class ConsentResponse(FakeResponse):
        text = "<html><body>Before you continue to Google Search</body></html>"

    monkeypatch.setattr(module.httpx, "get", lambda *args, **kwargs: ConsentResponse())
    with caplog.at_level(logging.WARNING):
        assert GoogleProvider().search("安家") == []
    assert "页面类型=consent" in caplog.text


def test_google_provider_identifies_javascript_retry_page(monkeypatch, caplog):
    import logging
    import core.search.google_provider as module

    class JavaScriptRetryResponse(FakeResponse):
        text = """<!DOCTYPE html><html lang="zh-CN"><head>
        <title>Google Search</title></head><body><noscript>
        <meta content="0;url=/httpservice/retry/enablejs?sei=test"
              http-equiv="refresh">
        <div>如果您在几秒钟内没有被重定向，请点击
        <a href="/httpservice/retry/enablejs?sei=test">此处</a></div>
        </noscript></body></html>"""

    monkeypatch.setattr(
        module.httpx, "get", lambda *args, **kwargs: JavaScriptRetryResponse()
    )

    def no_browser(*args, **kwargs):
        raise RuntimeError("browser unavailable")

    monkeypatch.setattr(module, "_render_with_browser", no_browser)
    with caplog.at_level(logging.WARNING):
        assert GoogleProvider().search("安家") == []
    assert "页面类型=javascript_required" in caplog.text
    assert "跳过该响应" in caplog.text


def test_google_provider_circuit_breaks_remaining_queries_for_batch(monkeypatch, caplog):
    import logging
    import core.search.google_provider as module

    class JavaScriptRetryResponse(FakeResponse):
        text = """<html><body><noscript>
        <meta http-equiv="refresh" content="0;url=/httpservice/retry/enablejs">
        </noscript></body></html>"""

    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs["params"]["q"])
        return JavaScriptRetryResponse()

    monkeypatch.setattr(module.httpx, "get", fake_get)

    def no_browser(*args, **kwargs):
        raise RuntimeError("browser unavailable")

    monkeypatch.setattr(module, "_render_with_browser", no_browser)
    provider = GoogleProvider()
    provider.begin_search_batch()

    with caplog.at_level(logging.WARNING):
        assert provider.search("安家") == []
    assert provider.is_available is False
    assert provider.search("安家 第1集") == []
    assert calls == ["安家"]
    assert "本轮搜索已熔断" in caplog.text

    provider.begin_search_batch()
    assert provider.is_available is True
