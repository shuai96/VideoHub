"""元数据服务的离线测试。"""


class FakeTMDb:
    is_configured = True

    def search(self, title, year=None):
        return [{
            "id": 42,
            "name": "不死法医",
            "first_air_date": "2014-09-22",
            "overview": "A medical examiner story.",
            "poster_path": "/poster.jpg",
            "_media_type": "tv",
        }]

    def details(self, media_type, item_id):
        assert media_type == "tv"
        assert item_id == 42
        return {
            "name": "不死法医",
            "original_name": "Forever",
            "first_air_date": "2014-09-22",
            "overview": "A medical examiner story.",
            "poster_path": "/poster.jpg",
            "backdrop_path": "/backdrop.jpg",
            "credits": {
                "crew": [{"job": "Director", "name": "Director A"}],
                "cast": [{"name": "Actor A"}, {"name": "Actor B"}],
            },
        }


def test_metadata_service_enriches_work_without_touching_episode_resources():
    from core.metadata.metadata_service import MetadataService
    from core.models import Episode, ParsedResource, Work

    resource = ParsedResource(url="https://example.org/watch/1", playable=True)
    work = Work(title="不死法医")
    work.add_episode(Episode(season=1, number=1, resources=[resource]))
    enriched = MetadataService(FakeTMDb()).enrich(work)

    assert enriched.original_title == "Forever"
    assert enriched.year == 2014
    assert enriched.poster_url == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert enriched.backdrop_url.endswith("/backdrop.jpg")
    assert enriched.director == "Director A"
    assert enriched.cast == ["Actor A", "Actor B"]
    assert enriched.episodes[(1, 1)].resources[0].url == resource.url
