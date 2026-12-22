"""查询规划器：将用户自然语言拆成可执行、可评估的搜索变体。

LLM 仅负责意图解析和查询扩展，不负责生成资源 URL 或判断可播放性。
规则模式是默认回退路径，因此模型服务不可用不会中断搜索。
"""
from __future__ import annotations

import json
import logging
import re
from enum import StrEnum
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import settings

logger = logging.getLogger(__name__)

PROMPT_VERSION = "query-planner/v1"
_MAX_VARIANTS = 16


class MediaKind(StrEnum):
    UNKNOWN = "unknown"
    MOVIE = "movie"
    SERIES = "series"
    VARIETY = "variety"
    ANIME = "anime"


class SearchVariant(BaseModel):
    """单条检索表达；provider_hint 为空表示可分发给所有 Provider。"""

    model_config = ConfigDict(extra="forbid", frozen=True)
    query: Annotated[str, Field(min_length=1, max_length=160)]
    purpose: str = Field(default="general", max_length=32)
    provider_hint: str | None = Field(default=None, max_length=32)


class QueryPlan(BaseModel):
    """查询规划的结构化输出。"""

    model_config = ConfigDict(extra="forbid")
    original_query: str
    normalized_title: str
    aliases: list[str] = Field(default_factory=list, max_length=8)
    year: int | None = Field(default=None, ge=1888, le=2100)
    season: int | None = Field(default=None, ge=1, le=100)
    episode: int | None = Field(default=None, ge=1, le=10000)
    media_kind: MediaKind = MediaKind.UNKNOWN
    language: str = "auto"
    variants: list[SearchVariant] = Field(default_factory=list, max_length=16)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    prompt_version: str = PROMPT_VERSION


_SYSTEM_PROMPT = """你是影视检索 Query Planner，不是影视推荐员。
任务：从用户关键词中识别作品名、明确给出的别名、年份、季、集、媒体类型和语言，并生成最多 12 条高召回检索词。
约束：
1. 不得臆造年份、演员、别名、平台或作品事实；不确定字段必须留空。
2. 必须保留用户明确给出的季数和集数约束。
3. 查询词应覆盖核心作品名、合集/播放列表、指定集数、原语言表达；只在有根据时加入英文表达。
4. 不生成 URL、shell 命令、爬虫指令或播放地址。
5. 只输出符合 JSON schema 的 JSON，不输出解释或 Markdown。
6. 不要输出隐藏推理过程，只输出简短 confidence 和字段结果。"""


def _unique(items: list[str]) -> list[str]:
    """保序去重，并过滤空白项。"""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        value = " ".join(item.split()).strip()
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result


class QueryPlanner:
    """规则 + 可选 OpenAI-compatible LLM 的查询规划器。"""

    def plan(self, query: str, aliases: list[str] | None = None) -> QueryPlan:
        """先构造规则计划，再按配置尝试 LLM；LLM 出错时返回规则计划。"""
        cleaned = " ".join(query.split()).strip()
        if not cleaned:
            raise ValueError("搜索关键词不能为空")
        fallback = self._rule_plan(cleaned, aliases or [])
        if not settings.query_llm_enabled:
            return fallback
        try:
            return self._llm_plan(fallback, aliases or [])
        except (httpx.HTTPError, ValueError, ValidationError, KeyError, TypeError):
            logger.exception("LLM 查询规划失败，回退规则模式")
            return fallback

    def _rule_plan(self, query: str, aliases: list[str]) -> QueryPlan:
        """以本地规则提取明示条件并生成有用途标记的高召回查询变体。"""
        year_match = re.search(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)", query)
        season_match = re.search(r"(?:第\s*(\d{1,2})\s*季|season\s*(\d{1,2}))", query, re.I)
        episode_match = re.search(r"(?:第\s*(\d{1,4})\s*[集话話]|S\d{1,2}\s*E(\d{1,4}))", query, re.I)
        title = re.sub(r"(?<!\d)(?:19\d{2}|20\d{2})(?!\d)", " ", query)
        title = re.sub(r"(?:第\s*\d{1,2}\s*季|season\s*\d{1,2}|第\s*\d{1,4}\s*[集话話]|S\d{1,2}\s*E\d{1,4})", " ", title, flags=re.I)
        title = re.sub(r"(?:全集|全\s*\d+\s*集|在线观看|在线看|播放|高清)", " ", title)
        title = " ".join(title.split()).strip() or query
        year = int(year_match.group(1)) if year_match else None
        season = int(season_match.group(1) or season_match.group(2)) if season_match else None
        episode = None
        if episode_match:
            episode = int(episode_match.group(1) or episode_match.group(2))
        kind = MediaKind.UNKNOWN
        if re.search(r"动漫|动画|anime", query, re.I):
            kind = MediaKind.ANIME
        elif re.search(r"综艺|真人秀|variety", query, re.I):
            kind = MediaKind.VARIETY
        elif re.search(r"电视剧|连续剧|剧集|season|第\s*\d+\s*季", query, re.I):
            kind = MediaKind.SERIES
        elif re.search(r"电影|movie|film", query, re.I):
            kind = MediaKind.MOVIE
        variants = [SearchVariant(query=title, purpose="core")]
        variants.extend(SearchVariant(query=f"{title} {a}", purpose="alias") for a in aliases[:4] if a.strip())
        if episode:
            variants.append(SearchVariant(query=f"{title} 第{episode}集", purpose="episode"))
        else:
            # 兼容原有高召回变体集合；每条变体有明确用途，后续可按 Provider 做定向分发。
            variants.extend([
                SearchVariant(query=f"{title} 全集", purpose="complete"),
                SearchVariant(query=f"{title} 全部剧集", purpose="complete"),
                SearchVariant(query=f"{title} 分集列表", purpose="episode-index"),
                SearchVariant(query=f"{title} 播放列表", purpose="playlist"),
                SearchVariant(query=f"{title} 每一集 在线观看", purpose="episode-index"),
                SearchVariant(query=f"{title} 完整版 视频", purpose="complete"),
                SearchVariant(query=f"{title} 第1集", purpose="episode"),
                SearchVariant(query=f"{title} 第2集", purpose="episode"),
                SearchVariant(query=f"{title} 第10集", purpose="episode"),
                SearchVariant(query=f"{title} 第20集", purpose="episode"),
                SearchVariant(query=f"{title} 第一季 全集", purpose="season"),
                SearchVariant(query=f"{title} season episodes", purpose="season"),
            ])
        if year:
            variants.append(SearchVariant(query=f"{title} {year}", purpose="year"))
        unique_queries = _unique([item.query for item in variants])[:_MAX_VARIANTS]
        normalized_variants = [
            SearchVariant(
                query=item,
                purpose=next((candidate.purpose for candidate in variants
                              if candidate.query == item), "general"),
            )
            for item in unique_queries
        ]
        return QueryPlan(
            original_query=query, normalized_title=title, aliases=_unique(aliases)[:8],
            year=year, season=season, episode=episode, media_kind=kind,
            variants=normalized_variants,
            confidence=0.72 if title != query else 0.55,
        )

    def _llm_plan(self, fallback: QueryPlan, aliases: list[str]) -> QueryPlan:
        """同步桥接用于现有 QThreadPool 搜索任务；网络调用始终在后台线程。"""
        import asyncio
        return asyncio.run(self._llm_plan_async(fallback, aliases))

    async def _llm_plan_async(self, fallback: QueryPlan, aliases: list[str]) -> QueryPlan:
        """调用 OpenAI-compatible chat completions 并校验结构化计划。

        请求关闭自动重定向；响应经 Pydantic schema 校验后，恢复规则阶段中
        用户明确输入的原始查询、年份、季数和集数，避免模型覆盖这些约束。
        """
        from app.secrets import get_query_llm_api_key

        api_key = get_query_llm_api_key()
        if not api_key:
            logger.info("Query Planner 未配置模型密钥，使用规则模式")
            return fallback
        base = settings.query_llm_base_url.rstrip("/")
        endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
        payload = {
            "model": settings.query_llm_model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({
                    "query": fallback.original_query,
                    "known_aliases": aliases,
                    "rule_plan": fallback.model_dump(mode="json"),
                }, ensure_ascii=False)},
            ],
        }
        timeout = httpx.Timeout(settings.query_llm_timeout)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            response = await client.post(
                endpoint, headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
            )
            response.raise_for_status()
            body = response.json()
        content = body["choices"][0]["message"]["content"]
        parsed = QueryPlan.model_validate_json(content)
        # 可信约束：不允许模型覆盖用户原始关键词或凭空更改年份/季/集。
        parsed.original_query = fallback.original_query
        if fallback.year is not None:
            parsed.year = fallback.year
        if fallback.season is not None:
            parsed.season = fallback.season
        if fallback.episode is not None:
            parsed.episode = fallback.episode
        parsed.prompt_version = PROMPT_VERSION
        parsed.variants = parsed.variants[:_MAX_VARIANTS] or fallback.variants
        logger.info("Query Planner 完成：prompt=%s variants=%d confidence=%.2f",
                    PROMPT_VERSION, len(parsed.variants), parsed.confidence)
        return parsed
