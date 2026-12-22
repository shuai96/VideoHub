"""仓储层：封装搜索历史、作品、剧集、收藏和观看进度的数据库读写。

调用方使用这里的函数访问 ORM；每项操作自行获取并关闭会话，结果以
基础类型或核心模型返回，避免 UI 页面直接依赖数据库表对象。
"""
from __future__ import annotations

from datetime import datetime
import json
import logging

from sqlalchemy import select

logger = logging.getLogger(__name__)

from database.models import (
    EpisodeRecord, FavoriteRecord, ResourceRecord, SearchRecord, WatchProgress,
    WorkRecord, MetadataRecord, get_session,
)


def _now() -> str:
    """生成秒级精度的本地 ISO 时间字符串，供记录字段排序和展示。"""
    return datetime.now().isoformat(timespec="seconds")


def add_search(query: str) -> None:
    """追加一条搜索记录；不会在此处合并或去重历史记录。"""
    with get_session() as s:
        s.add(SearchRecord(query=query, created_at=_now()))
        s.commit()


def recent_searches(limit: int = 10) -> list[str]:
    """按创建时间倒序读取搜索词，并仅在返回列表中去除重复项。"""
    with get_session() as s:
        rows = s.execute(
            select(SearchRecord).order_by(SearchRecord.created_at.desc()).limit(limit)
        ).scalars().all()
    seen, out = set(), []
    for r in rows:
        if r.query not in seen:
            seen.add(r.query)
            out.append(r.query)
    return out


def save_work(work) -> int:
    """插入或更新作品及其剧集、资源，提交后返回作品主键。

    已存在的作品按标题查找；作品字段仅在新值有内容时覆盖已有值。
    剧集按作品/季/集匹配，资源按剧集/URL匹配，已有记录不重复插入。
    """
    with get_session() as s:
        row = s.execute(select(WorkRecord).where(WorkRecord.title == work.title)).scalar_one_or_none()
        if row is None:
            row = WorkRecord(
                title=work.title, year=work.year, region=work.region,
                genre=",".join(work.genre), seasons=work.seasons,
                expected_episodes=work.expected_episodes, synopsis=work.synopsis,
            )
            s.add(row)
            s.flush()
        else:
            row.expected_episodes = work.expected_episodes or row.expected_episodes
            row.year = work.year or row.year
            row.region = work.region or row.region
            row.genre = ",".join(work.genre) if work.genre else row.genre
            row.seasons = work.seasons or row.seasons
            row.synopsis = work.synopsis or row.synopsis

        for ep in work.sorted_episodes():
            ep_row = s.execute(
                select(EpisodeRecord).where(
                    EpisodeRecord.work_id == row.id,
                    EpisodeRecord.season == ep.season,
                    EpisodeRecord.number == ep.number,
                )
            ).scalar_one_or_none()
            if ep_row is None:
                ep_row = EpisodeRecord(work_id=row.id, season=ep.season, number=ep.number, title=ep.title)
                s.add(ep_row)
                s.flush()
            for res in ep.resources:
                exists = s.execute(
                    select(ResourceRecord).where(
                        ResourceRecord.episode_id == ep_row.id, ResourceRecord.url == res.url
                    )
                ).scalar_one_or_none()
                if exists is None:
                    s.add(ResourceRecord(
                        episode_id=ep_row.id,
                        platform=res.platform.value if hasattr(res.platform, "value") else str(res.platform),
                        url=res.url, play_url=res.best_url, duration=res.duration,
                        playable=res.playable, title=res.title,
                    ))
        s.commit()
        return row.id


def save_metadata(work_id: int, work) -> None:
    """保存作品的元数据扩展字段；媒体直链和 API 凭据不会写入此表。"""
    payload = {
        "original_title": work.original_title,
        "poster_url": work.poster_url,
        "backdrop_url": work.backdrop_url,
        "director": work.director,
        "cast": work.cast,
        "media_type": work.media_type,
        "metadata_provider": work.metadata_provider,
    }
    with get_session() as s:
        row = s.execute(
            select(MetadataRecord).where(MetadataRecord.work_id == work_id)
        ).scalar_one_or_none()
        if row is None:
            row = MetadataRecord(work_id=work_id)
            s.add(row)
        row.provider = work.metadata_provider or "unknown"
        row.payload = json.dumps(payload, ensure_ascii=False)
        row.updated_at = _now()
        s.commit()


def get_episode_id(season: int, number: int, work_title: str | None = None) -> int | None:
    """按季号、集号查找剧集主键；提供作品标题时将查询限定到该作品。

    未提供标题时，若不同作品存在相同季集号，则返回主键最新的一条。
    """
    with get_session() as s:
        query = select(EpisodeRecord).where(
            EpisodeRecord.season == season,
            EpisodeRecord.number == number,
        )
        if work_title:
            query = query.join(WorkRecord, EpisodeRecord.work_id == WorkRecord.id).where(
                WorkRecord.title == work_title
            )
        ep = s.execute(query.order_by(EpisodeRecord.id.desc())).scalars().first()
        return ep.id if ep else None


def save_progress(episode_id: int, position: float, duration: float) -> None:
    """新增或覆盖指定剧集的播放位置、总时长和更新时间。"""
    with get_session() as s:
        row = s.execute(
            select(WatchProgress).where(WatchProgress.episode_id == episode_id)
        ).scalar_one_or_none()
        if row is None:
            row = WatchProgress(episode_id=episode_id)
            s.add(row)
        row.position = position
        row.duration = duration
        row.updated_at = _now()
        s.commit()


def load_progress(episode_id: int) -> float:
    """读取指定剧集的播放位置；无进度记录时返回 ``0.0``。"""
    with get_session() as s:
        wp = s.execute(
            select(WatchProgress).where(WatchProgress.episode_id == episode_id)
        ).scalar_one_or_none()
        return wp.position if wp else 0.0



def set_favorite(work_title: str, favorite: bool = True) -> bool:
    """设置作品收藏状态；作品尚未入库时返回 False。"""
    with get_session() as s:
        work = s.execute(select(WorkRecord).where(WorkRecord.title == work_title)).scalar_one_or_none()
        if work is None:
            return False
        row = s.execute(select(FavoriteRecord).where(FavoriteRecord.work_id == work.id)).scalar_one_or_none()
        if favorite and row is None:
            s.add(FavoriteRecord(work_id=work.id, created_at=_now()))
        elif not favorite and row is not None:
            s.delete(row)
        s.commit()
        return True


def is_favorite(work_title: str) -> bool:
    """判断指定标题的作品是否存在收藏关系。"""
    with get_session() as s:
        return s.execute(
            select(FavoriteRecord.id)
            .join(WorkRecord, FavoriteRecord.work_id == WorkRecord.id)
            .where(WorkRecord.title == work_title)
        ).first() is not None


def list_favorites(limit: int = 200) -> list[dict]:
    """按收藏时间倒序列出收藏作品，返回主键、标题、年份和收藏时间。

    查询条数限制在 1 至 1000 之间。
    """
    with get_session() as s:
        rows = s.execute(
            select(WorkRecord.id, WorkRecord.title, WorkRecord.year, FavoriteRecord.created_at)
            .join(FavoriteRecord, FavoriteRecord.work_id == WorkRecord.id)
            .order_by(FavoriteRecord.created_at.desc())
            .limit(max(1, min(limit, 1000)))
        ).all()
    return [
        {"work_id": row.id, "title": row.title, "year": row.year, "created_at": row.created_at}
        for row in rows
    ]


def list_watch_history(limit: int = 200) -> list[dict]:
    """按进度更新时间倒序列出已有进度的剧集及所属作品信息。

    查询条数限制在 1 至 1000 之间；结果不包含尚无进度记录的剧集。
    """
    with get_session() as s:
        rows = s.execute(
            select(
                WorkRecord.id, WorkRecord.title, EpisodeRecord.season,
                EpisodeRecord.number, EpisodeRecord.title.label("episode_title"),
                WatchProgress.position, WatchProgress.duration, WatchProgress.updated_at,
            )
            .join(EpisodeRecord, EpisodeRecord.work_id == WorkRecord.id)
            .join(WatchProgress, WatchProgress.episode_id == EpisodeRecord.id)
            .order_by(WatchProgress.updated_at.desc())
            .limit(max(1, min(limit, 1000)))
        ).all()
    return [
        {
            "work_id": row.id, "title": row.title, "season": row.season,
            "number": row.number, "episode_title": row.episode_title,
            "position": row.position, "duration": row.duration,
            "updated_at": row.updated_at,
        }
        for row in rows
    ]



def load_work(work_title: str):
    """按标题还原核心 ``Work`` 对象及其元数据、剧集和播放资源。

    作品不存在时返回 ``None``。无法识别的资源平台回退为 ``OTHER``；
    无效或类型不符的元数据载荷只记录异常，不阻止作品其余信息恢复。
    """
    from core.models import Episode, ParsedResource, Platform, Work

    with get_session() as s:
        row = s.execute(select(WorkRecord).where(WorkRecord.title == work_title)).scalar_one_or_none()
        if row is None:
            return None
        work = Work(
            title=row.title, year=row.year, region=row.region,
            genre=[item for item in (row.genre or "").split(",") if item],
            seasons=row.seasons, expected_episodes=row.expected_episodes,
            synopsis=row.synopsis or "",
        )
        metadata_row = s.execute(
            select(MetadataRecord).where(MetadataRecord.work_id == row.id)
        ).scalar_one_or_none()
        if metadata_row:
            try:
                metadata = json.loads(metadata_row.payload or "{}")
                work.original_title = metadata.get("original_title", "")
                work.poster_url = metadata.get("poster_url", "")
                work.backdrop_url = metadata.get("backdrop_url", "")
                work.director = metadata.get("director", "")
                work.cast = metadata.get("cast", [])
                work.media_type = metadata.get("media_type", "")
                work.metadata_provider = metadata.get("metadata_provider", metadata_row.provider)
            except (ValueError, TypeError):
                logger.exception("读取作品元数据失败：%s", work_title)
        episodes = s.execute(
            select(EpisodeRecord).where(EpisodeRecord.work_id == row.id)
            .order_by(EpisodeRecord.season, EpisodeRecord.number)
        ).scalars().all()
        for ep_row in episodes:
            ep = Episode(season=ep_row.season, number=ep_row.number, title=ep_row.title or "")
            resources = s.execute(
                select(ResourceRecord).where(ResourceRecord.episode_id == ep_row.id)
            ).scalars().all()
            for res in resources:
                try:
                    platform = Platform(res.platform)
                except ValueError:
                    platform = Platform.OTHER
                ep.add_resource(ParsedResource(
                    url=res.url, title=res.title or "", platform=platform,
                    duration=int(res.duration or 0), playable=bool(res.playable),
                ))
            work.add_episode(ep)
        return work


def list_works(limit: int = 200) -> list[dict]:
    """按标题升序列出本地作品摘要，查询条数限制在 1 至 1000 之间。"""
    with get_session() as s:
        rows = s.execute(
            select(WorkRecord.id, WorkRecord.title, WorkRecord.year, WorkRecord.region)
            .order_by(WorkRecord.title.asc())
            .limit(max(1, min(limit, 1000)))
        ).all()
    return [
        {"work_id": row.id, "title": row.title, "year": row.year, "region": row.region}
        for row in rows
    ]
