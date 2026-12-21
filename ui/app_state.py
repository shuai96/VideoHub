"""应用状态中心：持有当前 Work，信号驱动页面刷新，页面间解耦。"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.models import Work


class AppState(QObject):
    work_changed = Signal(object)
    episode_selected = Signal(int, int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._work: Work | None = None

    @property
    def work(self) -> Work | None:
        return self._work

    def set_work(self, work: Work | None) -> None:
        self._work = work
        self.work_changed.emit(work)

    def select_episode(self, season: int, number: int) -> None:
        self.episode_selected.emit(season, number)
