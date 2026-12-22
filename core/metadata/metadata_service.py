"""元数据聚合服务：只补充作品信息，不改变资源验证状态。"""
from __future__ import annotations

import logging

import httpx
import re
from difflib import SequenceMatcher

from core.metadata.tmdb_provider import TMDbProvider
from core.models import Work

logger = logging.getLogger(__name__)


def _normalize(value: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]", "", value.casefold())


class MetadataService:
    """可替换 Provider 的元数据用例服务。"""

    def __init__(self, provider: TMDbProvider | None = None) -> None:
        self.provider = provider or TMDbProvider()

    def enrich(self, work: Work) -> Work:
        if not self.provider.is_configured:
            logger.info("未配置 TMDb 凭据，保留现有影视信息")
            return work
        try:
            candidates = self.provider.search(work.title, work.year)
            if not candidates:
                return work
            target = _normalize(work.title)
            ranked = sorted(
                candidates,
                key=lambda item: SequenceMatcher(
                    None, target,
                    _normalize(str(item.get("name") or item.get("title") or "")),
                ).ratio(),
                reverse=True,
            )
            best = ranked[0]
            candidate_title = str(best.get("name") or best.get("title") or "")
            similarity = SequenceMatcher(None, target, _normalize(candidate_title)).ratio()
            if similarity < 0.45:
                logger.info("TMDb 候选匹配度不足：title=%r score=%.2f", work.title, similarity)
                return work
            media_type = str(best.get("_media_type", ""))
            details = self.provider.details(media_type, int(best["id"]))
            work.original_title = work.original_title or str(
                details.get("original_name") or details.get("original_title") or ""
            )
            work.year = work.year or _year(
                details.get("first_air_date") or details.get("release_date")
            )
            work.synopsis = work.synopsis or str(details.get("overview") or "")
            genres = details.get("genres") or []
            work.genre = work.genre or [
                str(item.get("name")) for item in genres if item.get("name")
            ]
            countries = details.get("production_countries") or []
            country_names = [str(item.get("name")) for item in countries if item.get("name")]
            if not country_names:
                country_names = [str(item) for item in details.get("origin_country", [])]
            work.region = work.region or " / ".join(country_names[:3])
            work.seasons = work.seasons or details.get("number_of_seasons")
            work.expected_episodes = work.expected_episodes or details.get("number_of_episodes")
            work.poster_url = work.poster_url or _image_url(details.get("poster_path"))
            work.backdrop_url = work.backdrop_url or _image_url(details.get("backdrop_path"))
            work.media_type = work.media_type or media_type
            credits = details.get("credits") or {}
            crew = credits.get("crew") or []
            directors = [str(person.get("name")) for person in crew
                         if person.get("job") == "Director" and person.get("name")]
            work.director = work.director or (", ".join(directors[:3]))
            cast = credits.get("cast") or []
            work.cast = work.cast or [
                str(person.get("name")) for person in cast[:12] if person.get("name")
            ]
            work.metadata_provider = "tmdb"
            logger.info("TMDb 元数据匹配成功：title=%r score=%.2f", work.title, similarity)
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            logger.exception("TMDb 元数据格式异常：%s", work.title)
        return work


def _year(date_value: object) -> int | None:
    if not isinstance(date_value, str) or len(date_value) < 4:
        return None
    try:
        return int(date_value[:4])
    except ValueError:
        return None


def _image_url(path: object) -> str:
    if not isinstance(path, str) or not path.startswith("/"):
        return ""
    return f"https://image.tmdb.org/t/p/w500{path}"
