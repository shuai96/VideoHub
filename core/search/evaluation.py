"""搜索召回率与准确率离线评估指标。

本模块只计算指标，不改变线上排序结果。评估数据应由人工标注集提供，
避免用模型自己生成的标签评估模型自身。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class SearchMetrics:
    """单次离线检索评估的排序、可播放性、重复率及剧集覆盖指标。"""

    precision_at_k: float
    recall_at_k: float
    reciprocal_rank: float
    ndcg_at_k: float
    playable_rate: float
    duplicate_rate: float
    episode_coverage: float | None


def precision_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """计算前 k 位相关结果占 k 的比例；列表较短时未命中位置仍计入分母。"""
    if k <= 0:
        raise ValueError("k 必须大于 0")
    selected = ranked_ids[:k]
    return sum(item in relevant_ids for item in selected) / k


def recall_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """计算前 k 位覆盖全部已标注相关 ID 的比例。"""
    if k <= 0:
        raise ValueError("k 必须大于 0")
    if not relevant_ids:
        return 0.0
    return sum(item in relevant_ids for item in ranked_ids[:k]) / len(relevant_ids)


def reciprocal_rank(ranked_ids: Sequence[str], relevant_ids: set[str]) -> float:
    """返回首个相关结果名次的倒数；未命中时为零。"""
    for index, item in enumerate(ranked_ids, start=1):
        if item in relevant_ids:
            return 1.0 / index
    return 0.0


def ndcg_at_k(ranked_ids: Sequence[str], relevant_ids: set[str], k: int) -> float:
    """按二值相关性计算截断 DCG，并除以理想排序的 DCG。"""
    if k <= 0:
        raise ValueError("k 必须大于 0")
    dcg = sum(
        (1.0 if item in relevant_ids else 0.0) / math.log2(index + 1)
        for index, item in enumerate(ranked_ids[:k], start=1)
    )
    ideal_hits = min(len(relevant_ids), k)
    ideal = sum(1.0 / math.log2(index + 1) for index in range(1, ideal_hits + 1))
    return dcg / ideal if ideal else 0.0


def evaluate_search(
    ranked_ids: Sequence[str],
    relevant_ids: set[str],
    *,
    playable_ids: set[str] | None = None,
    unique_resource_ids: set[str] | None = None,
    expected_episodes: int | None = None,
    found_episodes: int | None = None,
    k: int = 10,
) -> SearchMetrics:
    """汇总检索质量；未提供的评估维度保持中性/None。"""
    total = len(ranked_ids)
    playable_rate = (
        len(playable_ids or set()) / total if total else 0.0
    )
    duplicate_rate = (
        1.0 - len(unique_resource_ids) / total
        if total and unique_resource_ids is not None else 0.0
    )
    coverage = None
    if expected_episodes and expected_episodes > 0 and found_episodes is not None:
        coverage = min(1.0, max(0.0, found_episodes / expected_episodes))
    return SearchMetrics(
        precision_at_k=precision_at_k(ranked_ids, relevant_ids, k),
        recall_at_k=recall_at_k(ranked_ids, relevant_ids, k),
        reciprocal_rank=reciprocal_rank(ranked_ids, relevant_ids),
        ndcg_at_k=ndcg_at_k(ranked_ids, relevant_ids, k),
        playable_rate=playable_rate,
        duplicate_rate=max(0.0, duplicate_rate),
        episode_coverage=coverage,
    )
