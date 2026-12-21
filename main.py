#!/usr/bin/env python3
"""VideoSearch 入口。

用法：
  python main.py search "不死法医" [--parse] [--fallback] [--json PATH]
  python main.py demo
  python main.py ui
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from app.bootstrap import bootstrap
from core.episodes.episode_service import EpisodeService
from core.models import ParsedResource, ResultCategory
from core.parser.ytdlp_parser import YTDLPParser
from core.search.search_service import SearchService

logger = logging.getLogger(__name__)


def cmd_search(args: argparse.Namespace) -> None:
    bootstrap()
    from database import repository as repo

    repo.add_search(args.query)
    service = SearchService(force_fallback=args.fallback)
    results = service.search(args.query)

    print(f"\n=== 搜索结果：{len(results)} 条 ===")
    for i, r in enumerate(results, 1):
        print(f"{i:2}. [{r.category.value:10}] [{r.platform.label}] {r.title[:50]}")

    svc = EpisodeService(args.query, aliases=args.alias)
    works_meta = [r for r in results if r.category == ResultCategory.WORK]
    expected = svc.infer_expected_episodes(works_meta)
    meta = svc.infer_metadata(works_meta)
    print(f"\n=== 作品识别：{args.query} ===")
    print(f"  年份: {meta.get('year', '未知')} | 地区: {meta.get('region', '未知')} | 预期集数: {expected or '未知'}")

    parsed: list[ParsedResource] = []
    if args.parse:
        targets = [
            r for r in results
            if r.category in (ResultCategory.RESOURCE, ResultCategory.COLLECTION)
            and svc.is_relevant(f"{r.title} {r.snippet}")
        ]
        print(f"\n=== yt-dlp 解析 {len(targets)} 个候选页面 ===")
        parsed = YTDLPParser().parse_many([r.url for r in targets])
        for r in parsed:
            status = "可播放" if r.playable else ("失败" if r.error else "无直链")
            print(f"  [{status}] E{r.episode} {r.title[:40]} ({r.duration}s)")

    work = svc.build_work(results, parsed)
    report = svc.completeness(work)
    print(f"\n=== 剧集清单（共 {len(work.sorted_episodes())} 集）===")
    for ep in work.sorted_episodes():
        sources = "+".join(r.platform.label for r in ep.resources) or "-"
        print(f"  S{ep.season}E{ep.number:02} | {sources:12} | 可播放 {ep.playable_count} | {ep.title[:30]}")

    print(f"\n=== 完整度检测 ===")
    print(f"  预期: {report.expected or '未知'} | 找到: {report.found} | 缺失: {report.missing} | 可播放: {report.playable}")
    if report.missing_numbers:
        print(f"  缺失集号: {report.missing_numbers[:20]}{' ...' if len(report.missing_numbers) > 20 else ''}")

    try:
        work_id = repo.save_work(work)
        print(f"\n已保存数据库（work_id={work_id}）")
    except Exception as exc:
        logger.warning("数据库保存失败：%s", exc)

    if args.json:
        out = Path(args.json)
        payload = {
            "query": args.query, "expected_episodes": expected,
            "episodes": [
                {"season": e.season, "number": e.number, "title": e.title,
                 "playable": e.is_playable,
                 "resources": [{"platform": r.platform.value, "url": r.url,
                                "duration": r.duration, "playable": r.playable}
                               for r in e.resources]}
                for e in work.sorted_episodes()
            ],
            "completeness": {"expected": report.expected, "found": report.found,
                             "missing": report.missing, "playable": report.playable},
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON 已导出：{out}")


def cmd_demo(args: argparse.Namespace) -> None:
    bootstrap()
    from core.demo_data import build_work_for_title

    work = build_work_for_title("不死法医")
    rep = EpisodeService("不死法医").completeness(work)
    print("\n=== [DEMO] 不死法医 ===")
    print(f"作品: {work.title} | 预期: {work.expected_episodes} | 简介: {work.synopsis[:30]}...")
    print(f"剧集(排序): {[f'S{e.season}E{e.number:02}' for e in work.sorted_episodes()]}")
    print(f"完整度: 预期={rep.expected} 找到={rep.found} 缺失={rep.missing} 可播放={rep.playable}")
    print("核心链路验证通过 ✓")


def cmd_ui(args: argparse.Namespace) -> None:
    from ui.main_window import run_app
    run_app()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="videosearch", description="VideoSearch 全网视频搜索与剧集整理工具")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="搜索并处理影视资源")
    p.add_argument("query")
    p.add_argument("--alias", nargs="*", default=[])
    p.add_argument("--parse", action="store_true")
    p.add_argument("--fallback", action="store_true")
    p.add_argument("--json", metavar="PATH")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("demo", help="用 fixture 验证完整链路")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("ui", help="启动桌面 UI")
    p.set_defaults(func=cmd_ui)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
