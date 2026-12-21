#!/usr/bin/env python3
"""VideoSearch 入口。

用法：
  python main.py search "不死法医" [--parse] [--fallback] [--json PATH]
  python main.py ui
  python main.py --log-level DEBUG search "不死法医" --parse
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from app.bootstrap import LOG_LEVEL_CHOICES, bootstrap
from core.episodes.episode_service import EpisodeService
from core.models import ParsedResource, ResultCategory
from core.search.search_service import SearchService

logger = logging.getLogger(__name__)


def cmd_search(args: argparse.Namespace) -> None:
    bootstrap(log_level=_effective_level(args), log_commands=_effective_command_log(args))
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
        print(f"\n=== yt-dlp 解析 {len(targets)} 个候选页面（合集自动展开）===")
        from core.parser.resource_parser import parse_resources
        parsed = parse_resources([r.url for r in targets])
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



def cmd_ui(args: argparse.Namespace) -> None:
    from ui.main_window import run_app
    run_app(log_level=_effective_level(args), log_commands=_effective_command_log(args))


def cmd_doctor(args: argparse.Namespace) -> None:
    bootstrap(log_level=_effective_level(args), log_commands=_effective_command_log(args))
    from core.toolchain import probe_all

    print("\n=== 工具链真实探测 ===")
    for s in probe_all():
        mark = "OK  " if s.available else "FAIL"
        print(f"[{mark}] {s.name:8} {s.path}")
        print(f"        {s.detail}")


def _effective_level(args: argparse.Namespace) -> str | None:
    """子命令 --log-level 优先，其次全局，最后配置/环境变量。"""
    return getattr(args, "log_level", None) or getattr(args, "log_level_global", None)


def _effective_command_log(args: argparse.Namespace) -> bool | None:
    if getattr(args, "no_command_log", False) or getattr(args, "no_command_log_global", False):
        return False
    return None


def _add_log_args(parser: argparse.ArgumentParser, *, global_scope: bool = False) -> None:
    suffix = "_global" if global_scope else ""
    parser.add_argument("--log-level", dest=f"log_level{suffix}",
                        choices=LOG_LEVEL_CHOICES, default=None,
                        help="日志级别开关（默认取配置/环境变量 VIDEO_SEARCH_LOG_LEVEL）")
    parser.add_argument("--no-command-log", dest=f"no_command_log{suffix}",
                        action="store_true", help="关闭「每次执行的命令与结果」打印")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="videosearch", description="VideoSearch 全网视频搜索与剧集整理工具")
    _add_log_args(parser, global_scope=True)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="搜索并处理影视资源")
    p.add_argument("query")
    p.add_argument("--alias", nargs="*", default=[])
    p.add_argument("--parse", action="store_true")
    p.add_argument("--fallback", action="store_true")
    p.add_argument("--json", metavar="PATH")
    _add_log_args(p)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("ui", help="启动桌面 UI")
    _add_log_args(p)
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("doctor", help="检测 ddgr / yt-dlp / mpv 真实可用性")
    _add_log_args(p)
    p.set_defaults(func=cmd_doctor)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
