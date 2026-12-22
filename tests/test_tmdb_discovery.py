"""TMDb 目录映射测试，不访问外网。"""


def test_tmdb_discover_normalizes_popular_and_latest_items(monkeypatch):
    from core.metadata.tmdb_provider import TMDbProvider

    provider = TMDbProvider(token="unit-test-token")

    def fake_get(path, params=None):
        if path == "/trending/all/week":
            return {"results": [{
                "id": 7, "media_type": "movie", "title": "Demo Movie",
                "release_date": "2025-01-01", "poster_path": "/demo.jpg",
            }]}
        if path == "/movie/now_playing":
            return {"results": [{
                "id": 8, "title": "Latest Movie", "release_date": "2026-01-01",
                "poster_path": None,
            }]}
        if path == "/tv/on_the_air":
            return {"results": [{
                "id": 9, "name": "Latest Series", "first_air_date": "2026-02-01",
            }]}
        return {"results": []}

    monkeypatch.setattr(provider, "_get", fake_get)
    popular = provider.discover("all", latest=False, limit=6)
    latest = provider.discover("all", latest=True, limit=6)

    assert popular[0]["title"] == "Demo Movie"
    assert popular[0]["year"] == "2025"
    assert popular[0]["poster_url"].endswith("/demo.jpg")
    assert {item["title"] for item in latest} == {"Latest Movie", "Latest Series"}
