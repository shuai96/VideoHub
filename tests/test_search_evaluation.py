"""搜索质量指标测试。"""
import pytest

from core.search.evaluation import (
    evaluate_search, ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank,
)


def test_precision_recall_and_mrr():
    ranked = ["a", "x", "b", "y"]
    relevant = {"a", "b", "c"}
    assert precision_at_k(ranked, relevant, 2) == 0.5
    assert recall_at_k(ranked, relevant, 3) == pytest.approx(2 / 3)
    assert reciprocal_rank(ranked, relevant) == 1.0


def test_ndcg_rewards_relevant_results_at_the_top():
    relevant = {"a", "b"}
    assert ndcg_at_k(["a", "b", "x"], relevant, 3) > ndcg_at_k(["x", "a", "b"], relevant, 3)


def test_evaluation_reports_playable_duplicate_and_episode_metrics():
    metrics = evaluate_search(
        ["a", "b", "c", "d"], {"a", "c"},
        playable_ids={"a", "b"}, unique_resource_ids={"a", "b", "c"},
        expected_episodes=10, found_episodes=8, k=4,
    )
    assert metrics.playable_rate == 0.5
    assert metrics.duplicate_rate == 0.25
    assert metrics.episode_coverage == 0.8


def test_metric_k_must_be_positive():
    with pytest.raises(ValueError):
        precision_at_k(["a"], {"a"}, 0)
