"""UI 测试（离屏）：导航同步、数据流、单实例。"""
import pytest

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _active(w):
    return [k for k, b in w.nav_buttons.items() if b.isChecked()]


def test_navigation_sync(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui.main_window import MainWindow

    w = MainWindow()
    try:
        for key in ("search", "episodes", "home"):
            QTest.mouseClick(w.nav_buttons[key], Qt.LeftButton)
            assert _active(w) == [key]
    finally:
        w.close()


def test_data_flow(qapp):
    from ui.main_window import MainWindow

    w = MainWindow()
    try:
        w._on_open_detail("不死法医")
        assert _active(w) == ["detail"]
        assert w.state.work.title == "不死法医"
        assert "不死法医" in w.detail_page.title_label.text()
        assert w.episode_page.grid.count() == 22
        assert w.player_page.episode_list.count() == 22
    finally:
        w.player_page.stop_playback()
        w.close()


def test_single_instance_key():
    from ui.main_window import _INSTANCE_KEY
    assert isinstance(_INSTANCE_KEY, str) and _INSTANCE_KEY


def test_global_search_controls_are_clickable(qapp):
    """Hidden MPV surface must not intercept global search mouse events."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ui.main_window import MainWindow

    w = MainWindow()
    try:
        w.show()
        QTest.qWait(100)

        # The top-level search input should accept mouse focus.
        QTest.mouseClick(w.top_input, Qt.LeftButton)
        assert w.top_input.hasFocus()

        # The global-search navigation item should switch the stacked page.
        QTest.mouseClick(w.nav_buttons["search"], Qt.LeftButton)
        assert w.stack.currentWidget() is w.search_page
        assert w.nav_buttons["search"].isChecked()

        # The search-page input should also be focusable after navigation.
        QTest.mouseClick(w.search_page.input, Qt.LeftButton)
        assert w.search_page.input.hasFocus()
    finally:
        w.close()
