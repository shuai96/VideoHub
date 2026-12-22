from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.models import Episode, ParsedResource, Platform, Work
from database import repository as repo
from database.models import Base


def _isolated_db(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(repo, "get_session", lambda: factory())
    return engine


def test_save_restore_history_and_favorites(monkeypatch):
    engine = _isolated_db(monkeypatch)
    try:
        resource = ParsedResource(
            url="https://example.org/watch/1",
            title="Episode 1",
            platform=Platform.OTHER,
            duration=1800,
            playable=True,
        )
        episode = Episode(season=1, number=1, title="Pilot", resources=[resource])
        work = Work(title="Example Show", year=2024, expected_episodes=1,
                    original_title="Original Example", poster_url="https://image.example/poster.jpg",
                    director="Director", cast=["Actor A", "Actor B"], metadata_provider="tmdb")
        work.add_episode(episode)

        work_id = repo.save_work(work)
        repo.save_metadata(work_id, work)
        episode_id = repo.get_episode_id(1, 1, "Example Show")
        assert episode_id is not None
        repo.save_progress(episode_id, 321.0, 1800.0)

        history = repo.list_watch_history()
        assert len(history) == 1
        assert history[0]["title"] == "Example Show"
        assert history[0]["position"] == 321.0

        assert repo.set_favorite("Example Show", True)
        assert repo.is_favorite("Example Show")
        assert repo.list_favorites()[0]["title"] == "Example Show"

        restored = repo.load_work("Example Show")
        assert restored is not None
        assert restored.episodes[(1, 1)].is_playable
        assert restored.episodes[(1, 1)].resources[0].url == resource.url
        assert restored.original_title == "Original Example"
        assert restored.poster_url == "https://image.example/poster.jpg"
        assert restored.director == "Director"
        assert restored.cast == ["Actor A", "Actor B"]

        assert repo.set_favorite("Example Show", False)
        assert not repo.is_favorite("Example Show")
    finally:
        engine.dispose()
