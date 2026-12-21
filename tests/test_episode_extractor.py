"""集数提取测试。"""
import pytest
from core.parser.episode_extractor import extract


@pytest.mark.parametrize("text,season,episode,total", [
    ("不死法医 S01E05 中字", 1, 5, None),
    ("Forever 1x12", 1, 12, None),
    ("不死法医 第1季第03集", 1, 3, None),
    ("不死法医 第22集 完结", None, 22, None),
    ("不死法医 EP18", None, 18, None),
    ("不死法医 22-01", None, 22, None),
    ("不死/法医 全22集（超清中字）", None, None, 22),
    ("不死法医 剧情介绍（1-22全集）大结局", None, None, 22),
    ("不死法医 第一季 全集", 1, None, None),
    ("完全无关的文本", None, None, None),
])
def test_extract(text, season, episode, total):
    h = extract(text)
    assert (h.season, h.episode, h.total_episodes) == (season, episode, total)
