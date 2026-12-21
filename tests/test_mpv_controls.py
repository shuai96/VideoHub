from core.player.mpv_player import MpvPlayer


def test_ytdl_url_is_wrapped_once():
    assert MpvPlayer._input_url("https://example.org/video", True) == "ytdl://https://example.org/video"
    assert MpvPlayer._input_url("ytdl://https://example.org/video", True) == "ytdl://https://example.org/video"
    assert MpvPlayer._input_url("https://example.org/video", False) == "https://example.org/video"


def test_volume_and_speed_are_clamped(monkeypatch):
    player = MpvPlayer(headless=True)
    calls = []
    monkeypatch.setattr(player, "set_property", lambda name, value: calls.append((name, value)))
    player.set_volume(150)
    player.set_speed(9.0)
    assert player._volume == 100
    assert player._speed == 2.0
    assert calls == [("volume", 100), ("speed", 2.0)]


def test_track_selection_validates_property(monkeypatch):
    player = MpvPlayer(headless=True)
    calls = []
    monkeypatch.setattr(player, "set_property", lambda name, value: calls.append((name, value)))
    player.select_track("aid", 2)
    player.select_track("sid", "no")
    assert calls == [("aid", 2), ("sid", "no")]
