"""确保没有写死的演示数据：分类、首页、详情、剧集页均依赖真实输入。"""
import pytest

from core.models import Episode, ParsedResource, Platform, ResultCategory, Work
from core.search.ddgr_provider import classify_result

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("title", [
    "某剧 全37集", "某剧 共12集", "某剧 全集", "某剧 完整第三季",
    "某剧 1-24集全", "Some Show Season 2", "某剧 播放列表",
])
def test_collection_detection_is_generic(title):
    """任意剧目、任意集数都应识别为合集，不依赖写死的 22/24。"""
    assert classify_result(title, "https://www.bilibili.com/video/BV1")[0] == ResultCategory.COLLECTION


def test_single_episode_is_not_collection():
    assert classify_result("某剧 第03集", "https://www.bilibili.com/video/BV2")[0] == ResultCategory.RESOURCE


def test_work_season_numbers_come_from_data():
    work = Work("某剧")
    assert work.season_numbers() == []
    assert work.first_season is None
    work.add_episode(Episode(season=2, number=1))
    work.add_episode(Episode(season=2, number=2))
    work.add_episode(Episode(season=5, number=1))
    assert work.season_numbers() == [2, 5]
    assert work.first_season == 2


def test_completeness_defaults_to_real_season():
    from core.episodes.episode_service import EpisodeService

    work = Work("某剧", expected_episodes=3)
    work.add_episode(Episode(season=2, number=1, resources=[
        ParsedResource(url="u1", playable=True)]))
    rep = EpisodeService("某剧").completeness(work)
    assert rep.season == 2
    assert rep.found == 1
    assert rep.playable == 1


def test_detail_page_does_not_hardcode_series_type(qapp):
    from ui.app_state import AppState
    from ui.pages.detail_page import DetailPage

    page = DetailPage(AppState())
    work = Work("某剧")
    work.add_episode(Episode(season=3, number=1, resources=[
        ParsedResource(url="u", platform=Platform.BILIBILI, playable=True)]))
    page.on_work_changed(work)
    assert "电视剧" not in page.meta_label.text()
    assert "第3季" in page.meta_label.text()
    assert "第3季" in page.completeness_label.text()


def test_episode_page_renders_real_season(qapp):
    from ui.app_state import AppState
    from ui.pages.episode_page import EpisodePage

    page = EpisodePage(AppState())
    work = Work("某剧")
    work.add_episode(Episode(season=2, number=1, resources=[
        ParsedResource(url="u", playable=True)]))
    work.add_episode(Episode(season=2, number=2))
    page.on_work_changed(work)
    assert page.season_box.count() == 1
    assert page.season_box.itemData(0) == 2
    assert "第2季" in page.title_label.text()
    assert page.grid.count() == 2


def test_home_page_continue_watching_comes_from_database(qapp):
    """首页继续观看必须来自真实观看进度，而不是写死的剧名。"""
    from PySide6.QtWidgets import QLabel, QPushButton
    from database import repository as repo
    from database.models import init_db
    from ui.pages.home_page import HomePage

    init_db()
    page = HomePage()
    recent = repo.list_watch_history(5)
    buttons = [b.text() for b in page.recent_card.findChildren(QPushButton)]
    if recent:
        assert len(buttons) == len(recent)
        assert all(row["title"] in label for row, label in zip(recent, buttons))
    else:
        assert buttons == []
        labels = [l.text() for l in page.recent_card.findChildren(QLabel)]
        assert "暂无观看记录" in labels


def test_home_page_source_has_no_title_whitelist():
    from pathlib import Path
    source = Path(__file__).resolve().parent.parent / "ui" / "pages" / "home_page.py"
    text = source.read_text(encoding="utf-8")
    assert "不死法医" not in text
    assert "绝命毒师" not in text


def test_settings_page_log_level_switch(qapp, monkeypatch):
    from app.bootstrap import current_level_name, set_log_level
    from app.config import settings
    from ui.pages.settings_page import SettingsPage

    # SettingsPage 会把本机持久化的搜索源开关写回全局 settings；
    # 快照后恢复，避免影响后续用例。
    for key in ("ddgr_enabled", "bing_enabled", "google_enabled", "baidu_enabled"):
        monkeypatch.setattr(settings, key, getattr(settings, key))
    set_log_level("INFO")
    page = SettingsPage()
    assert page.level_box.currentText() == "INFO"
    page.level_box.setCurrentText("DEBUG")
    assert current_level_name() == "DEBUG"
    page.command_check.setChecked(False)
    from app.config import settings
    assert settings.log_commands is False
    page.command_check.setChecked(True)
    set_log_level("INFO")