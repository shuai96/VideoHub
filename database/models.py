"""SQLAlchemy 模型：搜索记录/作品/剧集/资源/观看进度。"""
from __future__ import annotations

from sqlalchemy import (
    Boolean, Column, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, create_engine,
)
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


class SearchRecord(Base):
    __tablename__ = "search_records"
    id = Column(Integer, primary_key=True, autoincrement=True)
    query = Column(String(255), nullable=False, index=True)
    created_at = Column(String(32), nullable=False)


class WorkRecord(Base):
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
    """独立保存元数据 Provider 的扩展字段，避免破坏既有作品表结构。"""
    __tablename__ = "metadata_records"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, unique=True, index=True)
    provider = Column(String(32), nullable=False, default="")
    payload = Column(Text, nullable=False, default="{}")
    updated_at = Column(String(32), nullable=False)


class EpisodeRecord(Base):
    __tablename__ = "episodes"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, index=True)
    season = Column(Integer, nullable=False, default=1)
    number = Column(Integer, nullable=False)
    title = Column(String(255), default="")
    __table_args__ = (UniqueConstraint("work_id", "season", "number", name="uq_episode"),)


class ResourceRecord(Base):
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
    __tablename__ = "favorites"
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_id = Column(Integer, ForeignKey("works.id"), nullable=False, unique=True, index=True)
    created_at = Column(String(32), nullable=False)


class WatchProgress(Base):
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
    global _engine
    if _engine is None:
        settings.ensure_dirs()
        _engine = create_engine(
            f"sqlite:///{settings.db_path}",
            connect_args={"check_same_thread": False},
        )
    return _engine


def get_session():
    global SessionLocal
    if SessionLocal is None:
        SessionLocal = sessionmaker(bind=get_engine(), expire_on_commit=False)
    return SessionLocal()


def init_db() -> None:
    Base.metadata.create_all(bind=get_engine())
