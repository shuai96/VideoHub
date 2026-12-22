"""SQLite 数据层的 SQLAlchemy 模型及按需初始化的引擎、会话工厂。

作品、剧集、资源及观看进度分别存储；扩展元数据单独保存在
``metadata_records``，避免将第三方字段混入作品主表。
"""
from __future__ import annotations

from sqlalchemy import (
    Boolean, Column, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, create_engine,
)
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """所有 ORM 表模型共用的 SQLAlchemy 声明式基类。"""

    pass


class SearchRecord(Base):
    """一次搜索记录；创建时间用于按时间倒序读取搜索历史。"""

    __tablename__ = "search_records"
    id = Column(Integer, primary_key=True, autoincrement=True)
    query = Column(String(255), nullable=False, index=True)
    created_at = Column(String(32), nullable=False)


class WorkRecord(Base):
    """影视作品主记录，以标题唯一标识，并保存基础作品信息。"""

    __tablename__ = "works"
    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(255), nullable=False, index=True)
    original_title = Column(String(255), default="")
    year = Column(Integer, nullable=True)
    region = Column(String(64), default="")
    genre = Column(String(255), default="")
    seasons = Column(Integer, nullable=True)
    expected_episodes = Column(Integer, nullable=True)
    synopsis = Column(Text, default="")
    __table_args__ = (UniqueConstraint("title", name="uq_work_title"),)


class MetadataRecord(Base):
    """与作品一对一关联的元数据扩展字段，以 JSON 文本保存载荷。"""

    __tablename__ = "metadata_records"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, unique=True, index=True)
    provider = Column(String(32), nullable=False, default="")
    payload = Column(Text, nullable=False, default="{}")
    updated_at = Column(String(32), nullable=False)


class EpisodeRecord(Base):
    """作品中的一集；作品、季号和集号的组合具有唯一性。"""

    __tablename__ = "episodes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, index=True)
    season = Column(Integer, nullable=False, default=1)
    number = Column(Integer, nullable=False)
    title = Column(String(255), default="")
    __table_args__ = (UniqueConstraint("work_id", "season", "number", name="uq_episode"),)


class ResourceRecord(Base):
    """某集的一个播放来源及其解析状态、线路和时长信息。"""

    __tablename__ = "resources"
    id = Column(Integer, primary_key=True, autoincrement=True)
    episode_id = Column(Integer, ForeignKey("episodes.id"), nullable=False, index=True)
    platform = Column(String(32), default="other")
    url = Column(String(512), nullable=False)
    play_url = Column(Text, default="")
    duration = Column(Integer, default=0)
    playable = Column(Boolean, default=False)
    title = Column(String(255), default="")
    __table_args__ = (UniqueConstraint("episode_id", "url", name="uq_resource"),)


class FavoriteRecord(Base):
    """作品收藏关系；每个作品最多对应一条收藏记录。"""

    __tablename__ = "favorites"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, unique=True, index=True)
    created_at = Column(String(32), nullable=False)


class WatchProgress(Base):
    """每集唯一的播放进度快照，包含播放位置、总时长和更新时间。"""

    __tablename__ = "watch_progress"
    id = Column(Integer, primary_key=True, autoincrement=True)
    episode_id = Column(Integer, ForeignKey("episodes.id"), nullable=False, index=True)
    position = Column(Float, default=0.0)
    duration = Column(Float, default=0.0)
    updated_at = Column(String(32), nullable=False)
    __table_args__ = (UniqueConstraint("episode_id", name="uq_progress"),)


_engine = None
SessionLocal = None


def get_engine():
    """按需创建并缓存 SQLite 引擎，同时确保数据库所需目录存在。"""
    global _engine
    if _engine is None:
        settings.ensure_dirs()
        _engine = create_engine(
            f"sqlite:///{settings.db_path}",
            connect_args={"check_same_thread": False},
        )
    return _engine


def get_session():
    """创建一个新的 ORM 会话；会话工厂在首次调用时初始化。"""
    global SessionLocal
    if SessionLocal is None:
        SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return SessionLocal()


def init_db() -> None:
    """按当前模型定义创建尚不存在的数据库表。"""
    Base.metadata.create_all(bind=get_engine())
