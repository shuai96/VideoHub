"""Query Planner 的规则模式必须无网络、可复现且保留用户约束。"""
from core.search.query_planner import MediaKind, QueryPlanner


def test_rule_plan_extracts_year_season_and_episode():
    plan = QueryPlanner().plan("不死法医 2014 第1季 第03集")
    assert plan.normalized_title == "不死法医"
    assert plan.year == 2014
    assert plan.season == 1
    assert plan.episode == 3
    assert any("第3集" in item.query for item in plan.variants)


def test_rule_plan_generates_high_recall_variants():
    plan = QueryPlanner().plan("绝命毒师 全集")
    queries = [item.query for item in plan.variants]
    assert "绝命毒师" in queries
    assert any("全集" in item for item in queries)
    assert any("播放列表" in item for item in queries)
    assert len(queries) == len(set(queries))


def test_rule_plan_accepts_user_aliases_without_inventing_them():
    plan = QueryPlanner().plan("Forever", aliases=["不死法医"])
    assert plan.aliases == ["不死法医"]
    assert any("不死法医" in item.query for item in plan.variants)


def test_rule_plan_classifies_anime():
    assert QueryPlanner().plan("某作品 动漫").media_kind == MediaKind.ANIME


def test_empty_query_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        QueryPlanner().plan("   ")
