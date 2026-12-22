"""跨平台播放器工厂与降级链测试。"""


class FakeBackend:
    supports_controls = True

    def __init__(self, succeeds: bool):
        self.succeeds = succeeds
        self.wid = None
        self.started = False
        self.stopped = False

    def start(self, url, start_time=0.0, use_ytdl=False):
        self.started = True
        return self.succeeds

    def stop(self):
        self.stopped = True

    def load_url(self, *args, **kwargs): pass
    def pause(self): pass
    def resume(self): pass
    def toggle_pause(self): pass
    def seek(self, *args, **kwargs): pass
    def set_volume(self, *args, **kwargs): pass
    def set_speed(self, *args, **kwargs): pass
    def get_tracks(self): return []
    def select_track(self, *args, **kwargs): pass


def test_player_chain_tries_next_backend_after_failure():
    from core.player.factory import PlayerChain

    primary = FakeBackend(False)
    fallback = FakeBackend(True)
    chain = PlayerChain([primary, fallback])
    chain.wid = 123
    assert chain.start("https://example.com/video")
    assert primary.started and fallback.started
    assert chain.supports_controls is True
    assert primary.wid == 123
    assert fallback.wid == 123


def test_player_chain_exposes_external_fallback_capabilities():
    from core.player.factory import PlayerChain
    from core.player.system_player import SystemDefaultPlayer

    external = SystemDefaultPlayer()
    chain = PlayerChain([external])
    assert chain.supports_controls is False
    assert external.supports_controls is False



def test_mpv_cli_backend_declares_embedded_controls():
    from core.player.mpv_player import MpvPlayer

    assert MpvPlayer.supports_controls is True


def test_player_chain_handles_backend_without_capability_attribute():
    from core.player.factory import PlayerChain

    class LegacyBackend:
        def start(self, *args, **kwargs): return True
        def stop(self): pass

    chain = PlayerChain([LegacyBackend()])
    assert chain.start("https://example.com/video")
    assert chain.supports_controls is False
