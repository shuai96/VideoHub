"""应用状态中心：持有当前 Work，信号驱动页面刷新，页面间解耦。"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.models import Work


class AppState(QObject):
    """页面共享的当前作品状态及剧集选择通知中心。

    页面订阅信号以同步各自展示状态；状态本身只保存当前作品对象，
    不负责导航、数据库访问或播放操作。``work_changed`` 发送当前作品
    或 ``None``；``episode_selected`` 发送季号和集号。
    """

    work_changed = Signal(object)
    episode_selected = Signal(int, int)

    def __init__(self, parent=None) -> None:
        """初始化空状态；可传入 QObject 父对象以纳入 Qt 对象生命周期。"""
        super().__init__(parent)
        self._work: Work | None = None

    @property
    def work(self) -> Work | None:
        """返回当前共享作品；尚未选择作品时为 ``None``。"""
        return self._work

    def set_work(self, work: Work | None) -> None:
        """更新当前作品并立即通知所有 ``work_changed`` 订阅者。"""
        self._work = work
        self.work_changed.emit(work)

    def select_episode(self, season: int, number: int) -> None:
        """广播选中的季号与集号，不在状态中心保存选中项。"""
        self.episode_selected.emit(season, number)
