"""CLI entrypoint and command routing for agy-usage."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.live import Live
from rich.table import Table

from agy_usage import __version__
from agy_usage.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_DATA_DIR,
    load_config,
    remove_alias,
    set_alias,
)
from agy_usage.parser import load_all_transcripts
from agy_usage.render import (
    build_watch_panel,
    render_stats,
    render_summary,
)
from agy_usage.stats import (
    SessionStats,
    UsageReport,
    build_usage_report,
    filter_alerts_by_window,
    sort_sessions,
)


def _build_shared_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    parent.add_argument(
        "--data-dir",
        type=Path,
        help=f"覆盖日志扫描根目录 (默认: {DEFAULT_DATA_DIR} 或 $AGY_DATA_DIR)",
    )
    parent.add_argument(
        "--config",
        type=Path,
        help=f"覆盖本地配置文件路径 (默认: {DEFAULT_CONFIG_PATH})",
    )
    parent.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="输出机器可读的 JSON (watch 不支持)",
    )
    parent.add_argument(
        "--no-cost",
        action="store_true",
        help="隐藏参考 API 美元估算与费用汇总",
    )
    return parent


def _build_parser() -> argparse.ArgumentParser:
    shared = _build_shared_parent()
    parser = argparse.ArgumentParser(
        prog="agy-usage",
        description="纯本地、只读 Antigravity (AGY) 用量与上下文统计终端工具",
        parents=[shared],
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--detail",
        action="store_true",
        default=argparse.SUPPRESS,
        help="总览中展开完整分项与分模型统计",
    )
    parser.add_argument(
        "--conv",
        type=str,
        default=argparse.SUPPRESS,
        help="按 UUID 前缀、标题或备注名指定查看对话",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        default=argparse.SUPPRESS,
        help="配合 --json 精简输出 (菜单栏用): 去掉各对话 recent_steps，缓存失效告警只保留近 5h",
    )

    subparsers = parser.add_subparsers(dest="command")

    p_stats = subparsers.add_parser(
        "stats",
        parents=[shared],
        help="综合统计: 分模型、对话排行、5h/7d 趋势与健康告警",
    )
    p_stats.add_argument(
        "--top",
        type=int,
        default=None,
        help="显示对话排行条数 (默认: 5；加 --all 时默认: 20)",
    )
    p_stats.add_argument(
        "--sort",
        choices=("recent", "total", "uncached", "context", "cost"),
        default="recent",
        help="对话排行排序方式 (默认: recent)",
    )
    p_stats.add_argument(
        "--all",
        action="store_true",
        help="展开 5h 分段趋势、全部历史告警并默认展示 Top 20 对话",
    )

    p_watch = subparsers.add_parser(
        "watch",
        parents=[shared],
        help="实时盯盘: 监控活跃对话上下文与近期轮次变化",
    )
    p_watch.add_argument("--interval", type=float, default=2.0, help="刷新间隔秒数 (默认: 2.0)")
    p_watch.add_argument("--conv", type=str, default=None, help="按 UUID 前缀、标题或备注名指定监控对话")
    p_watch.add_argument("--once", action="store_true", help="仅输出一次快照后退出")

    p_alias = subparsers.add_parser(
        "alias",
        parents=[shared],
        help="管理本地对话备注: 列表 / 绑定 / 移除",
    )
    p_alias.add_argument("prefix", nargs="?", default=None, help="对话 UUID 或短前缀")
    p_alias.add_argument("name", nargs="?", default=None, help="本地备注名")
    p_alias.add_argument(
        "--rm",
        metavar="PREFIX",
        dest="rm_prefix",
        default=None,
        help="移除指定 UUID 或前缀的备注",
    )

    return parser


def _resolve_data_dir(args: argparse.Namespace) -> Path:
    explicit = getattr(args, "data_dir", None)
    if explicit is not None:
        return Path(explicit).expanduser()
    env_dir = os.environ.get("AGY_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return DEFAULT_DATA_DIR


def _resolve_config_path(args: argparse.Namespace) -> Path | None:
    cfg = getattr(args, "config", None)
    return Path(cfg).expanduser() if cfg is not None else None


def _emit_json(payload: object) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _load_report(data_dir: Path, config_path: Path | None) -> UsageReport:
    cfg = load_config(config_path)
    parsed = load_all_transcripts(data_dir)
    return build_usage_report(parsed, cfg, data_dir)


def _compact_payload(payload: dict[str, object], report: UsageReport) -> None:
    """Shrink root --json for the menubar: drop per-session step traces (keep the compact context_trace
    for unarchived sessions), keep only 5h cache-miss alerts."""
    for sess in payload.get("sessions") or []:  # type: ignore[union-attr]
        if isinstance(sess, dict):
            sess.pop("recent_steps", None)
            if sess.get("is_archived"):
                sess["context_trace"] = []
    recent_miss, _ = filter_alerts_by_window(report, "5h")
    keep = {(a.conv_id, a.step_index, a.timestamp_local) for a in recent_miss}
    payload["cache_miss_alerts"] = [
        item
        for item in payload.get("cache_miss_alerts") or []  # type: ignore[union-attr]
        if isinstance(item, dict)
        and (item.get("conv_id"), item.get("step_index"), item.get("timestamp_local")) in keep
    ]


def _match_session(report: UsageReport, conv_filter: str | None) -> SessionStats | None:
    if not conv_filter:
        return report.active_session
    needle = conv_filter.strip().lower()
    if not needle:
        return report.active_session
    matches = [
        s
        for s in report.sessions
        if s.conv_id.lower().startswith(needle)
        or (s.alias is not None and s.alias.lower() == needle)
        or (s.title is not None and needle in s.title.lower())
    ]
    if not matches:
        return None
    unarchived_matches = [s for s in matches if not s.is_archived]
    pool = unarchived_matches if unarchived_matches else matches
    return max(pool, key=lambda s: s.last_active_ts)


def _handle_alias(args: argparse.Namespace, config_path: Path | None, json_output: bool, console: Console) -> int:
    rm_prefix = args.rm_prefix
    prefix = args.prefix
    name = args.name

    if rm_prefix is not None:
        if prefix is not None or name is not None or not rm_prefix.strip():
            sys.stderr.write("用法: agy-usage alias --rm <短UUID>\n")
            return 2
        target_path, removed = remove_alias(rm_prefix, config_path)
        if json_output:
            _emit_json({"action": "rm", "prefix": rm_prefix.strip(), "removed": removed, "config_path": str(target_path)})
        elif removed:
            console.print(f"[green]已移除备注[/green]: {rm_prefix.strip()} ({target_path})")
        else:
            console.print(f"[yellow]未找到匹配的备注键[/yellow]: {rm_prefix.strip()}")
        return 0

    if prefix is None and name is None:
        resolved_cfg = (config_path or DEFAULT_CONFIG_PATH).expanduser()
        cfg = load_config(config_path)
        if json_output:
            _emit_json({"config_path": str(resolved_cfg), "aliases": cfg.aliases})
        else:
            if not cfg.aliases:
                console.print("[dim]暂未设置任何对话备注。使用 agy-usage alias <短UUID> <备注名> 添加。[/dim]")
            else:
                table = Table(title="本地对话备注表", header_style="bold cyan")
                table.add_column("UUID / 前缀", style="cyan")
                table.add_column("备注名", style="bold")
                for k, v in sorted(cfg.aliases.items()):
                    table.add_row(k, v)
                console.print(table)
            exists_tag = "已存在" if resolved_cfg.is_file() else "默认未创建，添加备注时自动生成"
            console.print(f"[dim]配置文件: {resolved_cfg} ({exists_tag})[/dim]")
        return 0

    if prefix is not None and name is not None:
        saved = set_alias(prefix, name, config_path)
        if json_output:
            _emit_json({"action": "set", "prefix": prefix.strip(), "name": name.strip(), "config_path": str(saved)})
        else:
            console.print(f"[green]已保存备注[/green]: {prefix.strip()} -> {name.strip()} ({saved})")
        return 0

    sys.stderr.write("用法: agy-usage alias <短UUID> <备注名>  或  agy-usage alias --rm <短UUID>\n")
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    command = args.command
    json_output = bool(getattr(args, "json_output", False))
    show_cost = not bool(getattr(args, "no_cost", False))
    config_path = _resolve_config_path(args)
    data_dir = _resolve_data_dir(args)
    console_kwargs: dict[str, object] = {}
    if not sys.stdout.isatty():
        cols_env = os.environ.get("COLUMNS", "").strip()
        console_kwargs["width"] = int(cols_env) if cols_env.isdigit() and int(cols_env) > 0 else 130
    console = Console(**console_kwargs)  # type: ignore[arg-type]

    if command == "alias":
        return _handle_alias(args, config_path, json_output, console)

    if command == "watch":
        if json_output:
            sys.stderr.write("Error: --json is not supported with watch.\n")
            return 2
        interval = max(0.2, float(args.interval))
        conv_filter = args.conv
        if args.once:
            report = _load_report(data_dir, config_path)
            sess = _match_session(report, conv_filter)
            console.print(build_watch_panel(sess, report, show_cost, interval, conv_filter))
            return 0
        try:
            with Live(console=console, refresh_per_second=2, transient=False) as live:
                while True:
                    report = _load_report(data_dir, config_path)
                    sess = _match_session(report, conv_filter)
                    live.update(build_watch_panel(sess, report, show_cost, interval, conv_filter))
                    time.sleep(interval)
        except KeyboardInterrupt:
            return 0

    report = _load_report(data_dir, config_path)

    if command == "stats":
        show_all = bool(args.all)
        raw_top = args.top if args.top is not None else (20 if show_all else 5)
        effective_top = max(1, raw_top)
        alert_window = "all" if show_all else "24h"
        alert_limit = 20 if show_all else 10

        if json_output:
            full = report.to_dict(include_cost=show_cost)
            session_pool = (
                report.sessions
                if show_all
                else [s for s in report.sessions if not s.is_archived]
            )
            ordered = sort_sessions(session_pool, args.sort)[:effective_top]
            ordered_ids = {s.conv_id for s in ordered}
            session_by_id = {
                item["conv_id"]: item  # type: ignore[index]
                for item in full["sessions"]  # type: ignore[union-attr]
                if item["conv_id"] in ordered_ids  # type: ignore[index]
            }
            filtered_miss, filtered_bloat = filter_alerts_by_window(report, alert_window)
            miss_dicts = [a.to_dict() for a in filtered_miss[:alert_limit]]
            bloat_dicts = [a.to_dict() for a in filtered_bloat]
            if not show_cost:
                for item in miss_dicts:
                    item.pop("estimated_cost_usd", None)
            _emit_json(
                {
                    "generated_at_local": full["generated_at_local"],
                    "data_dir": full["data_dir"],
                    "sort": args.sort,
                    "top": effective_top,
                    "alert_window": alert_window,
                    "total_conversations": full["total_conversations"],
                    "models": full["models"],
                    "sessions": [session_by_id[s.conv_id] for s in ordered],
                    "rolling_5h": full["rolling_5h"],
                    "trends_5h": full["trends_5h"],
                    "last_7d": full["last_7d"],
                    "trends_7d": full["trends_7d"],
                    "total_context_bloat_alerts": len(report.context_bloat_alerts),
                    "total_cache_miss_alerts": len(report.cache_miss_alerts),
                    "context_bloat_alerts": bloat_dicts,
                    "cache_miss_alerts": miss_dicts,
                }
            )
            return 0

        render_stats(
            report,
            top=effective_top,
            sort_by=args.sort,
            show_cost=show_cost,
            console=console,
            show_all=show_all,
        )
        return 0

    if json_output:
        payload = report.to_dict(include_cost=show_cost)
        if getattr(args, "compact", False):
            _compact_payload(payload, report)
        _emit_json(payload)
        return 0

    conv_filter: str | None = getattr(args, "conv", None)
    focus_session = _match_session(report, conv_filter) if conv_filter is not None else report.active_session
    render_summary(
        report,
        show_cost,
        console,
        detail=bool(getattr(args, "detail", False)),
        focus_session=focus_session,
        conv_filter=conv_filter,
    )
    return 0
