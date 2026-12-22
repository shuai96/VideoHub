#!/usr/bin/env python3
"""VideoSearch 命令行入口。

本模块负责解析命令行参数并分派到对应子命令；实际搜索、桌面界面和
工具链探测分别由各自的服务层完成。日志参数既可放在子命令前，也可
放在子命令后；具体覆盖关系由 ``_effective_level`` 统一处理。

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
    # 先设置日志并初始化数据库，再延迟加载 repository，避免命令启动前
    # 由该模块导入触发额外的数据库依赖。
    bootstrap(log_level=_effective_level(args), log_commands=_effective_command_log(args))
    from database import repository as repo

    # 记录查询后执行可播放资源搜索；后续的作品识别、剧集归并与完整度
    # 统计均基于本次搜索返回的上下文和解析结果。
    repo.add_search(args.query)
    service = SearchService(force_fallback=args.fallback)
    outcome = service.search_playable(
        args.query, progress_cb=lambda msg: print(f"  … {msg}"))
    results = outcome.playable

    print(f"\n=== 可播放搜索结果：{len(results)} 条"
          f"（探测 {outcome.examined} 条视频候选 / {outcome.pages} 页，资讯不计）===")
    for i, r in enumerate(results, 1):
        print(f"{i:2}. [{r.category.value:10}] [{r.platform.label}] {r.title[:50]}")

    svc = EpisodeService(args.query, aliases=args.alias)
    works_meta = [r for r in outcome.context if r.category == ResultCategory.WORK]
    expected = svc.infer_expected_episodes(works_meta)
    meta = svc.infer_metadata(works_meta)
    print(f"\n=== 作品识别：{args.query} ===")
    print(f"  年份: {meta.get('year', '未知')} | 地区: {meta.get('region', '未知')} | 预期集数: {expected or '未知'}")

    # 搜索过程产生的解析结果始终用于构建剧集清单；--parse 仅控制是否
    # 在终端单独展示解析明细。
    parsed: list[ParsedResource] = outcome.parsed
    if args.parse:
        print(f"\n=== 验证阶段解析明细（共 {len(parsed)} 条资源）===")
        for r in parsed:
            status = "可播放" if r.playable else ("失败" if r.error else "无直链")
            print(f"  [{status}] E{r.episode} {r.title[:40]} ({r.duration}s)")

    work = svc.build_work(outcome.context, parsed)
    report = svc.completeness(work)
    print(f"\n=== 剧集清单（共 {len(work.sorted_episodes())} 集）===")
    for ep in work.sorted_episodes():
        sources = "+".join(r.platform.label for r in ep.resources) or "-"
        print(f"  S{ep.season}E{ep.number:02} | {sources:12} | 可播放 {ep.playable_count} | {ep.title[:30]}")

    print(f"\n=== 完整度检测 ===")
    print(f"  预期: {report.expected or '未知'} | 找到: {report.found} | 缺失: {report.missing} | 可播放: {report.playable}")
    if report.missing_numbers:
        print(f"  缺失集号: {report.missing_numbers[:20]}{' ...' if len(report.missing_numbers) > 20 else ''}")

    # 数据库保存失败只记录警告，不阻止终端报告或可选 JSON 导出。
    try:
        work_id = repo.save_work(work)
        print(f"\n已保存数据库（work_id={work_id}）")
    except Exception as exc:
        logger.warning("数据库保存失败：%s", exc)

    # JSON 导出是可选的；数据来自已整理的剧集及完整度报告。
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
    # UI 在需要时才导入；界面的日志与启动初始化由 run_app 接收相同配置。
    from ui.main_window import run_app
    run_app(log_level=_effective_level(args), log_commands=_effective_command_log(args))


def cmd_doctor(args: argparse.Namespace) -> None:
    # 探测子命令也先执行统一启动流程，之后才导入并调用工具链探测器。
    bootstrap(log_level=_effective_level(args), log_commands=_effective_command_log(args))
    from core.toolchain import probe_all

    print("\n=== 工具链真实探测 ===")
    for s in probe_all():
        mark = "OK  " if s.available else "FAIL"
        print(f"[{mark}] {s.name:8} {s.path}")
        print(f"        {s.detail}")


def _effective_level(args: argparse.Namespace) -> str | None:
    """确定 CLI 要传给启动层的日志级别。

    子命令位置的 ``--log-level`` 优先于子命令前的全局选项；两者均未
    指定时返回 ``None``，由启动层从配置（含环境变量）读取默认值。
    """
    return getattr(args, "log_level", None) or getattr(args, "log_level_global", None)


def _effective_command_log(args: argparse.Namespace) -> bool | None:
    """将关闭命令日志的 CLI 开关转换为启动层可选覆盖值。

    任一作用域指定 ``--no-command-log`` 时返回 ``False``；否则返回
    ``None``，保留配置中 ``log_commands`` 的当前值。
    """
    if getattr(args, "no_command_log", False) or getattr(args, "no_command_log_global", False):
        return False
    return None


def _add_log_args(parser: argparse.ArgumentParser, *, global_scope: bool = False) -> None:
    """给解析器注册日志选项，并用不同目的地保存全局/子命令值。"""
    suffix = "_global" if global_scope else ""
    parser.add_argument("--log-level", dest=f"log_level{suffix}",
                        choices=LOG_LEVEL_CHOICES, default=None,
                        help="日志级别开关（默认取配置/环境变量 VIDEO_SEARCH_LOG_LEVEL）")
    parser.add_argument("--no-command-log", dest=f"no_command_log{suffix}",
                        action="store_true", help="关闭「每次执行的命令与结果」打印")


def build_parser() -> argparse.ArgumentParser:
    """创建 CLI 参数树；子命令解析后通过 ``func`` 字段分派执行。"""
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
    """解析命令行并调用所选子命令的处理函数。"""
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
