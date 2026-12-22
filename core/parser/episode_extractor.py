"""从标题或页面 URL 提取可被明确识别的季号、集号和总集数。

多种格式按明确程度依次尝试；无法从文本确定的字段保持 ``None``，
不以资源数量或附近数字推测集号。``core_title`` 单独处理搜索修饰词，
不参与集号解析。
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class EpisodeHint:
    """一次文本解析得到的季、集、总集数及原始命中片段。"""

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
    """将当前正则支持的一至九、十至十九及整十/组合中文数词转为整数。"""
    if text in _CN:
        return _CN[text]
    if text.startswith("十"):
        return 10 + _CN.get(text[1:], 0)
    if "十" in text:
        a, b = text.split("十", 1)
        return _CN.get(a, 0) * 10 + (_CN.get(b, 0) if b else 0)
    return None


def extract(text: str, default_season: int | None = None) -> EpisodeHint:
    """从文本按优先级提取季集标记；默认季仅在集号和季号均缺失时应用。

    集号命中规则按 SxxExxx、中文季集、NxM、中文集、区间首项、E/EP 的顺序，
    以减少较强结构被较宽泛规则抢先解释的情况。
    """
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
    """提取「N-M全集」或多个「全/共 N 集」提示中的最大总集数。"""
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


# 搜索修饰词：用户常在剧名后追加这些词，它们不是剧名的一部分。
_SEARCH_MODIFIERS = re.compile(
    r"在线观看|免费观看|免费在线|在线播放|高清|超清|蓝光|中字|完整版|未删减|"
    r"电视剧|电影|动漫|动画|美剧|韩剧|日剧|国产剧|连续剧|剧集|"
    r"在线|观看|播放|下载|云播|视频|百度|网盘|资源|免费|大全|全集|全剧",
    re.I,
)
# 季/集数量短语：第X季、全N集、共N集、N集、Season N。
_EP_SEASON_STRIP = re.compile(
    r"第\s*[一二三四五六七八九十百\d]+\s*季"
    r"|[全共]\s*\d{1,3}\s*集"
    r"|\d{1,3}\s*集"
    r"|Season\s*\d+",
    re.I,
)
_TRIM_PUNCT = re.compile(r"[\s_/|·•\-—:：,，.。!！?？()（）\[\]【】《》\"'“”]+")


def core_title(query: str) -> str:
    """从搜索查询中提取核心剧名，剥离「全集/22集/在线观看」等修饰词。

    例：「不死法医 全集 22集 在线观看」→「不死法医」。
    相关性匹配若用整条查询，会因修饰词导致所有结果都被判为不相关。
    剥离后为空则退回原始查询，避免误删整个剧名。
    """
    text = query or ""
    text = _EP_SEASON_STRIP.sub(" ", text)
    text = _SEARCH_MODIFIERS.sub(" ", text)
    text = _TRIM_PUNCT.sub(" ", text).strip()
    return text or (query or "").strip()
