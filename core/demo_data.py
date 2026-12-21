"""演示数据：基于真实 ddgr fixture 构造完整 Work，供无网络时体验 UI 与测试。

数据来源是真实搜到的《不死法医》网页线索；分集资源为演示构造，
仅供 UI 交互演示，不代表真实可播放。生产链路由 SearchService + YTDLPParser 生成。
"""
from __future__ import annotations

import json
from pathlib import Path

from core.episodes.episode_service import EpisodeService
from core.models import Episode, ParsedResource, Platform, Work
from core.search.ddgr_provider import DDGRProvider

FIXTURE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "ddgr_forever.json"


def build_work_for_title(title: str = "不死法医") -> Work:
    """构造一个 22 集、混合多平台资源的演示 Work。"""
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    results = DDGRProvider()._parse_output(json.dumps(data, ensure_ascii=False))

    svc = EpisodeService(title, aliases=["Forever", "不朽法医"])
    work = svc.build_work(results, [])
    work.original_title = "Forever"
    work.year = 2014
    work.region = "美国"
    work.genre = ["悬疑", "犯罪"]
    work.seasons = 1
    work.expected_episodes = 22
    work.synopsis = "一位拥有不死之身的法医，在纽约协助警方调查各种案件，同时探索自己不朽生命的秘密。"

    platforms = [Platform.BILIBILI, Platform.TENCENT, Platform.IQIYI]
    for n in range(1, 23):
        ep = Episode(season=1, number=n, title=f"第 {n:02d} 集")
        p = platforms[n % len(platforms)]
        ep.add_resource(ParsedResource(
            url=f"https://demo.local/forever/s1e{n:02d}/{p.value}",
            title=f"{title} 第{n}集 [{p.label}]", platform=p,
            duration=2580 + (n % 5) * 60, season=1, episode=n,
            playable=(n % 3 != 0),
        ))
        if n % 4 == 0:
            p2 = platforms[(n + 1) % len(platforms)]
            ep.add_resource(ParsedResource(
                url=f"https://demo.local/forever/s1e{n:02d}/{p2.value}",
                title=f"{title} 第{n}集 [{p2.label}]", platform=p2,
                duration=2600, season=1, episode=n, playable=True,
            ))
        work.add_episode(ep)
    return work
