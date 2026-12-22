"""libVLC 后端契约与缺失依赖测试。"""
import sys
from types import SimpleNamespace


def test_vlc_backend_loads_media_and_exposes_eof(monkeypatch):
    from core.player.vlc_player import VLCPlayer

    class EventManager:
        def event_attach(self, *_args): pass

    class FakePlayer:
        def __init__(self): self.media = None; self.volume = 0; self.played = False
        def audio_set_volume(self, value): self.volume = value
        def event_manager(self): return EventManager()
        def set_media(self, media): self.media = media
        def play(self): self.played = True; return 0
        def stop(self): pass
        def release(self): pass
        def is_playing(self): return 1
        def get_time(self): return 12500
        def get_length(self): return 60000

    fake_player = FakePlayer()
    class Instance:
        def __init__(self, *_args): pass
        def media_player_new(self): return fake_player
        def media_new(self, url): return url
        def release(self): pass

    fake_vlc = SimpleNamespace(
        Instance=Instance,
        EventType=SimpleNamespace(MediaPlayerEndReached=1),
    )
    monkeypatch.setitem(sys.modules, "vlc", fake_vlc)
    player = VLCPlayer()
    assert player.start("https://example.test/video.mp4")
    assert fake_player.media == "https://example.test/video.mp4"
    assert player.time_pos == 12.5
    player._on_end(None)
    assert player.ended
    player.stop()


def test_player_factory_includes_vlc_as_fallback(monkeypatch):
    import core.player.factory as factory
    monkeypatch.setattr(factory.sys, "platform", "win32")
    chain = factory.create_player()
    assert [type(x).__name__ for x in chain._backends] == [
        "LibMpvPlayer", "VLCPlayer", "SystemDefaultPlayer"
    ]


def test_linux_factory_prefers_mpv_ipc_before_vlc(monkeypatch):
    import core.player.factory as factory
    monkeypatch.setattr(factory.sys, "platform", "linux")
    chain = factory.create_player()
    assert [type(x).__name__ for x in chain._backends] == [
        "LibMpvPlayer", "MpvPlayer", "VLCPlayer", "SystemDefaultPlayer"
    ]


def test_vlc_resolves_webpage_with_ytdlp(monkeypatch):
    import sys
    from types import SimpleNamespace
    from core.player.vlc_player import VLCPlayer

    class Extractor:
        def __init__(self, options): self.options = options
        def __enter__(self): return self
        def __exit__(self, *_args): pass
        def extract_info(self, url, download=False):
            assert url == "https://example.test/watch"
            assert download is False
            return {"url": "https://cdn.example.test/video.m3u8"}

    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=Extractor))
    assert VLCPlayer._resolve_media_url("https://example.test/watch") == (
        "https://cdn.example.test/video.m3u8"
    )
