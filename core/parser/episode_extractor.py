"""从标题提取季/集。无法确定返回 None，绝不猜测。"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class EpisodeHint:
    season: int | None
    episode: int | None
    total_episodes: int | None = None
    matched: str = ""


_RE_SEASON_EP = re.compile(r"\bS(\d{1,2})\s*E(\d{1,3})\b", re.I)
_RE_X = re.compile(r"\b(\d{1,2})x(\d{1,3})\b", re.I)
_RE_CN_SEASON_EP = re.compile(r"第\s*(\d{1,2})\s*季.*?第\s*(\d{1,3})\s*集")
_RE_CN_EP = re.compile(r"第\s*(\d{1,3})\s*集")
_RE_EP = re.compile(r"\bE(?:P)?\s*(\d{1,3})\b", re.I)
_RE_SPLIT = re.compile(r"\b(\d{1,3})\s*[-_]\s*\d{2,3}\b")
_RE_TOTAL = re.compile(r"[全共]\s*(\d{1,3})\s*集")
_RE_RANGE = re.compile(r"\d{1,3}\s*[-~]\s*(\d{1,3})\s*全集")
# URL 查询参数中的分集序号：B站多 P 视频 ?p=N、通用 ?ep=N / ?episode=N。
_RE_URL_PART = re.compile(
    r"[?&](?:p|part|partindex|ep|episode|episode_number|index)=(\d{1,4})(?=&|$|#)",
    re.I,
)

_CN = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _cn_to_int(text: str) -> int | None:
    if text in _CN:
        return _CN[text]
    if text.startswith("十"):
        return 10 + _CN.get(text[1:], 0)
    if "十" in text:
        a, b = text.split("十", 1)
        return _CN.get(a, 0) * 10 + (_CN.get(b, 0) if b else 0)
    return None


def extract(text: str, default_season: int | None = None) -> EpisodeHint:
    if not text:
        return EpisodeHint(None, None)

    total = _extract_total(text)
    season = episode = None
    matched = ""

    if (m := _RE_SEASON_EP.search(text)):
        season, episode = int(m.group(1)), int(m.group(2))
        matched = m.group(0)
    elif (m := _RE_CN_SEASON_EP.search(text)):
        season, episode = int(m.group(1)), int(m.group(2))
        matched = m.group(0)
    elif (m := _RE_X.search(text)):
        season, episode = int(m.group(1)), int(m.group(2))
        matched = m.group(0)
    elif (m := _RE_CN_EP.search(text)):
        episode = int(m.group(1))
        matched = m.group(0)
    elif (m := _RE_SPLIT.search(text)):
        episode = int(m.group(1))
        matched = m.group(0)
    elif (m := _RE_EP.search(text)):
        episode = int(m.group(1))
        matched = m.group(0)

    if season is None:
        if (sm := re.search(r"第\s*(\d{1,2})\s*季", text)):
            season = int(sm.group(1))
        elif (cn := re.search(r"第\s*([一二三四五六七八九十]+)\s*季", text)):
            season = _cn_to_int(cn.group(1))

    if episode is None and season is None and default_season is not None:
        season = default_season

    return EpisodeHint(season, episode, total, matched)


def _extract_total(text: str) -> int | None:
    if (m := _RE_RANGE.search(text)):
        return int(m.group(1))
    totals = [int(x) for x in _RE_TOTAL.findall(text)]
    return max(totals) if totals else None


def episode_from_url(url: str) -> int | None:
    """从 URL 查询参数提取分集序号（如 B站多 P 视频 ?p=N）。

    这是页面真实携带的分 P 序号，不是猜测；无法确定返回 None。
    """
    if not url:
        return None
    m = _RE_URL_PART.search(url)
    if not m:
        return None
    n = int(m.group(1))
    return n if n > 0 else None
