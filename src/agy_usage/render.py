"""Rich terminal views for agy-usage (clean Chinese labels, low visual clutter)."""

from __future__ import annotations

from rich import box
from rich.console import Console, Group
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agy_usage.stats import SessionStats, UsageReport, filter_alerts_by_window, sort_sessions

SORT_LABELS: dict[str, str] = {
    "recent": "最近活跃",
    "total": "总用量",
    "uncached": "未缓存输入",
    "context": "当前上下文",
    "cost": "参考费用",
}

ALERT_WINDOW_LABELS: dict[str, str] = {
    "24h": "近 24 小时",
    "7d": "近 7 天",
    "all": "全部历史",
}


def fmt_int(value: int) -> str:
    return f"{value:,}"


def fmt_compact(value: int) -> str:
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if abs_val < 1_000:
        return f"{value}"
    if abs_val < 1_000_000:
        return f"{sign}{abs_val / 1_000:.1f}K"
    if abs_val < 1_000_000_000:
        return f"{sign}{abs_val / 1_000_000:.2f}M"
    return f"{sign}{abs_val / 1_000_000_000:.2f}B"


def fmt_window(tokens: int | None) -> str | None:
    if tokens is None or tokens <= 0:
        return None
    if tokens >= 1_000_000:
        if tokens % 1_000_000 == 0 or tokens == 1_048_576:
            return f"{round(tokens / 1_000_000)}M"
        return f"{tokens / 1_000_000:.1f}M"
    if tokens >= 1_000:
        return f"{round(tokens / 1_000)}K"
    return str(tokens)


def _trunc_label(text: str, max_chars: int) -> str:
    return text if len(text) <= max_chars else (text[: max_chars - 1] + "…")


def _session_effective_model(sess: SessionStats) -> str:
    if sess.latest_model != "unknown":
        return sess.latest_model
    return sess.primary_model


def _format_session_model_label(sess: SessionStats, *, suffix: str = "") -> str:
    base = fmt_model(_session_effective_model(sess))
    known = [m for m in sess.models if m != "unknown"]
    if len(known) >= 2:
        return f"{base} (+{len(known) - 1}{suffix})"
    return base


def _session_heading(sess: SessionStats) -> str:
    name = escape(sess.display_name)
    model_str = escape(_format_session_model_label(sess, suffix="模型"))
    win_str = fmt_window(sess.model_context_window)
    model_info = f"{model_str} · 窗口 {win_str}" if win_str else model_str
    archived_tag = " · 已归档" if sess.is_archived else ""
    if sess.display_name != sess.short_id:
        return f"[cyan]{name}[/cyan]  [dim]({sess.short_id} · {model_info}{archived_tag})[/dim]"
    return f"[cyan]{sess.short_id}[/cyan]  [dim]({model_info}{archived_tag})[/dim]"


def fmt_pct(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def fmt_usd(amount: float) -> str:
    if 0 < amount < 0.01:
        return f"${amount:,.4f}"
    return f"${amount:,.2f}"


def fmt_local_dt(iso_str: str) -> str:
    if not iso_str:
        return "-"
    return iso_str[:16].replace("T", " ")


def fmt_short_dt(iso_str: str) -> str:
    if not iso_str:
        return "-"
    return iso_str[5:16].replace("T", " ")


def fmt_time_hm(iso_str: str) -> str:
    if not iso_str or len(iso_str) < 16:
        return fmt_short_dt(iso_str)
    return iso_str[11:16]


def fmt_model(model: str) -> str:
    return "早期未记录" if model == "unknown" else model


def fmt_delta(delta: int | None) -> Text:
    if delta is None:
        return Text("-", style="dim")
    if delta == 0:
        return Text("0", style="dim")
    if delta > 0:
        style = "yellow" if delta >= 20_000 else "cyan"
        return Text(f"+{fmt_compact(delta)}", style=style)
    return Text(f"-{fmt_compact(-delta)}", style="green")


def make_bar(value: int, max_value: int, width: int = 20) -> str:
    if max_value <= 0 or value <= 0:
        return "░" * width
    filled = max(1, min(width, round((value / max_value) * width)))
    return ("█" * filled) + ("░" * (width - filled))


def _make_trend_bar(value: int, max_value: int, width: int = 16) -> Text:
    if max_value <= 0 or value <= 0:
        return Text("-", style="dim")
    ratio = value / max_value
    filled = max(1, min(width, round(ratio * width)))
    bar = ("█" * filled) + (" " * (width - filled))
    pct_str = "<1%" if ratio < 0.005 else f"{round(ratio * 100):>3d}%"
    return Text.assemble((bar, "cyan"), (f" {pct_str}", "bold cyan" if value == max_value else "dim"))


def _hit_rate_style(rate: float) -> str:
    if rate >= 0.80:
        return "green"
    if rate >= 0.60:
        return "yellow"
    return "red"


def _bloat_badge(level: str) -> Text:
    if level == "compacted":
        return Text("已压缩 (待下轮更新)", style="bold cyan")
    if level == "high":
        return Text("已超建议线 (建议 /compact 或新开对话)", style="bold red")
    if level == "warn":
        return Text("偏大 (可考虑 /compact)", style="bold yellow")
    return Text("正常", style="green")


def _context_scale_parts(
    ctx: int,
    high_threshold: int,
    is_compacted_pending: bool = False,
    warn_threshold: int = 150_000,
) -> tuple[str, str, str]:
    cap = max(1, high_threshold)
    width = 20
    if is_compacted_pending:
        return (
            f"已压缩 · 待下轮更新 (压缩前 {fmt_compact(ctx)})",
            "░" * width,
            "cyan",
        )
    if ctx > cap:
        return (
            f"{fmt_compact(ctx)} · 已超 {fmt_compact(cap)} 建议线",
            "█" * width,
            "red",
        )
    pct = min(100, round((ctx / cap) * 100.0))
    bar = make_bar(ctx, cap, width=width)
    bar_style = "yellow" if ctx >= warn_threshold else "cyan"
    return f"{fmt_compact(ctx)} / {fmt_compact(cap)} ({pct}%)", bar, bar_style


def _render_empty_state(report: UsageReport, console: Console) -> None:
    msg = (
        f"[bold yellow]未发现有效模型轮次记录[/bold yellow]\n\n"
        f"扫描目录: [cyan]{report.data_dir}[/cyan]\n"
        f"发现文件: {report.files_scanned} 个 | 跳过残行: {report.skipped_lines} | 读取失败: {report.unreadable_files}\n\n"
        f"可使用 [bold]--data-dir <path>[/bold] 或环境变量 [bold]AGY_DATA_DIR[/bold] 指定日志目录。"
    )
    console.print(Panel(msg, title="agy-usage (纯本地只读)", border_style="yellow"))


def _footer_note(report: UsageReport) -> Text:
    parts = [
        f"数据源: {report.data_dir}",
        f"文件: {report.files_scanned}",
        f"有效对话: {report.total_conversations}",
        "纯本地只读元数据 (零正文 / 零网络)",
    ]
    if report.skipped_lines > 0:
        parts.append(f"跳过残缺行: {report.skipped_lines}")
    if report.unreadable_files > 0:
        parts.append(f"不可读文件: {report.unreadable_files}")
    return Text(" | ".join(parts), style="dim")


def render_summary(
    report: UsageReport,
    show_cost: bool,
    console: Console,
    detail: bool = False,
    focus_session: SessionStats | None = None,
    conv_filter: str | None = None,
) -> None:
    if report.summary.steps == 0:
        _render_empty_state(report, console)
        return

    has_conv_filter = conv_filter is not None and bool(conv_filter.strip())
    active = focus_session if has_conv_filter else (focus_session or report.active_session)
    if has_conv_filter and active is None:
        console.print(
            Panel(
                Text(f"未找到匹配的对话 ({conv_filter.strip()})", style="yellow"),
                title="指定对话",
                border_style="yellow",
            )
        )
    elif active is not None:
        scale_text, ctx_bar, bar_style = _context_scale_parts(
            active.latest_context,
            report.context_high_threshold,
            is_compacted_pending=active.is_compacted_pending,
            warn_threshold=report.context_warn_threshold,
        )
        active_grid = Table.grid(padding=(0, 2))
        active_grid.add_column(style="bold")
        active_grid.add_column()
        active_grid.add_row("指定对话:" if has_conv_filter else "活跃对话:", _session_heading(active))
        active_grid.add_row("最近活跃:", f"{fmt_short_dt(active.last_active_local)}  |  有效轮次: {active.steps}")
        active_grid.add_row(
            "实时上下文:",
            f"[bold]{scale_text}[/bold]  [{bar_style}]{ctx_bar}[/{bar_style}]",
        )
        active_grid.add_row(
            "本对话累计:",
            (
                f"总计 [bold]{fmt_compact(active.total)}[/bold] "
                f"(未缓存 {fmt_compact(active.uncached_input)} / 缓存复用 {fmt_compact(active.cache_read)} / "
                f"输出 {fmt_compact(active.output)})  |  峰值 {fmt_compact(active.peak_context)}"
            ),
        )
        active_grid.add_row(
            "缓存命中:",
            Text.assemble(
                (fmt_pct(active.latest_cache_hit_rate), _hit_rate_style(active.latest_cache_hit_rate)),
                ("  |  上下文状态: ", "default"),
                _bloat_badge(active.bloat_level),
            ),
        )
        console.print(
            Panel(
                active_grid,
                title="指定对话" if has_conv_filter else "当前活跃对话",
                border_style="cyan" if has_conv_filter else "green",
            )
        )

    overview = Table(
        title=f"用量概览  ({fmt_local_dt(report.generated_at_local)})",
        box=box.ROUNDED,
        header_style="bold cyan",
    )
    overview.add_column("时间段", style="bold")
    overview.add_column("轮次", justify="right")
    if detail:
        overview.add_column("未缓存输入", justify="right")
        overview.add_column("缓存复用", justify="right")
        overview.add_column("输出", justify="right")
        overview.add_column("总计", justify="right", style="bold")
    else:
        overview.add_column("总计", justify="right", style="bold")
        overview.add_column("未缓存输入", justify="right")
    overview.add_column("缓存命中", justify="right")
    if show_cost:
        overview.add_column("参考费用", justify="right", style="magenta")

    rows = [
        ("近 5 小时", report.rolling_5h),
        ("近 7 天", report.last_7d),
        ("历史累计", report.summary),
    ]
    for label, bucket in rows:
        hit_text = Text(fmt_pct(bucket.cache_hit_rate), style=_hit_rate_style(bucket.cache_hit_rate))
        cells: list[str | Text] = [label, fmt_int(bucket.steps)]
        if detail:
            cells.extend(
                [
                    fmt_compact(bucket.uncached_input),
                    fmt_compact(bucket.cache_read),
                    fmt_compact(bucket.output),
                    fmt_compact(bucket.total),
                ]
            )
        else:
            cells.extend([fmt_compact(bucket.total), fmt_compact(bucket.uncached_input)])
        cells.append(hit_text)
        if show_cost:
            cells.append(fmt_usd(bucket.estimated_cost_usd))
        overview.add_row(*cells)

    console.print(overview)

    pace = report.pace_5h
    pace_style_map = {
        "low": "green",
        "normal": "cyan",
        "high": "yellow",
        "peak": "bold red",
        "insufficient": "dim",
    }
    pace_style = pace_style_map.get(pace.level, "cyan")
    console.print(
        Text.assemble(
            ("近 5h 节奏: ", "bold"),
            (f"[{pace.label}] ", pace_style),
            (f"{fmt_compact(pace.current_tokens)} · {pace.detail_text}  ", "default"),
            (f"({pace.disclaimer})", "dim"),
        )
    )

    miss_5h = report.recent_5h_cache_miss_count
    bloat_24h = report.recent_24h_bloat_count
    if miss_5h == 0 and bloat_24h == 0:
        console.print("[green]近期健康提醒: 近 5h 无大上下文缓存失效 | 近 24h 无上下文膨胀对话[/green]")
    else:
        miss_5h_list, _ = filter_alerts_by_window(report, "5h")
        _, bloat_24h_list = filter_alerts_by_window(report, "24h")
        console.print(
            f"[yellow]近期健康提醒: 近 5h 缓存失效 {miss_5h} 次 | 近 24h 膨胀对话 {bloat_24h} 个[/yellow]"
        )
        for item in bloat_24h_list[:2]:
            level_txt = "上下文过高" if item.level == "high" else "上下文偏大"
            level_style = "bold red" if item.level == "high" else "yellow"
            advice = "建议 /compact 或新开对话" if item.level == "high" else "可考虑 /compact"
            console.print(
                Text.assemble(
                    ("  • [", "dim"),
                    (level_txt, level_style),
                    ("] ", "dim"),
                    (_trunc_label(item.display_name, 18), "bold cyan"),
                    (f" ({fmt_compact(item.latest_context)} · {advice})", "default"),
                )
            )
        for item in miss_5h_list[:2]:
            console.print(
                Text.assemble(
                    ("  • [", "dim"),
                    ("缓存失效", "red"),
                    ("] ", "dim"),
                    (f"{fmt_short_dt(item.timestamp_local)} ", "dim"),
                    (_trunc_label(item.display_name, 18), "bold cyan"),
                    (
                        f" T{item.planner_turn_index} ({fmt_compact(item.step_context)}, 命中 {fmt_pct(item.cache_hit_rate)})",
                        "default",
                    ),
                )
            )
        if len(bloat_24h_list) > 2 or len(miss_5h_list) > 2:
            console.print("[dim]  ... 更多告警详情请运行 agy-usage stats --all[/dim]")

    if show_cost:
        console.print(
            f"[dim]参考费用为本地估算 API 等价，非 Pro 实际账单（缓存已省约 {fmt_usd(report.summary.cache_saved_usd)}，可用 --no-cost 隐藏）[/dim]"
        )

    if detail and report.models:
        console.print()
        render_models(report, show_cost, console, show_footer=False)

    hint = "常用命令: agy-usage stats (详细统计) · agy-usage watch (实时盯盘) · agy-usage alias (对话备注)"
    if not detail:
        hint += "  (加 --detail 查看完整分项与分模型)"
    console.print(f"[dim]{hint}[/dim]")
    console.print(_footer_note(report))


def render_models(
    report: UsageReport,
    show_cost: bool,
    console: Console,
    show_footer: bool = True,
) -> None:
    if report.summary.steps == 0:
        _render_empty_state(report, console)
        return

    table = Table(
        title="按模型分拆用量",
        box=box.ROUNDED,
        header_style="bold cyan",
    )
    table.add_column("模型", style="bold", min_width=12, overflow="fold")
    table.add_column("对话数", justify="right", no_wrap=True)
    table.add_column("轮次", justify="right", no_wrap=True)
    table.add_column("未缓存", justify="right", no_wrap=True)
    table.add_column("缓存复用", justify="right", no_wrap=True)
    table.add_column("输出", justify="right", no_wrap=True)
    table.add_column("总计", justify="right", style="bold", no_wrap=True)
    table.add_column("缓存命中", justify="right", no_wrap=True)
    if show_cost:
        table.add_column("参考费用", justify="right", style="magenta", no_wrap=True)

    for m in report.models:
        row: list[str | Text] = [
            fmt_model(m.model),
            fmt_int(m.conversations),
            fmt_int(m.steps),
            fmt_compact(m.uncached_input),
            fmt_compact(m.cache_read),
            fmt_compact(m.output),
            fmt_compact(m.total),
            Text(fmt_pct(m.cache_hit_rate), style=_hit_rate_style(m.cache_hit_rate)),
        ]
        if show_cost:
            row.append(fmt_usd(m.estimated_cost_usd))
        table.add_row(*row)

    console.print(table)
    if show_footer:
        console.print(_footer_note(report))


def render_sessions(
    report: UsageReport,
    top: int,
    sort_by: str,
    show_cost: bool,
    console: Console,
    show_footer: bool = True,
    show_alias_hint: bool = True,
    include_archived: bool = False,
) -> None:
    if report.summary.steps == 0:
        _render_empty_state(report, console)
        return

    session_pool = (
        report.sessions
        if include_archived
        else [s for s in report.sessions if not s.is_archived]
    )
    sort_label = SORT_LABELS.get(sort_by, sort_by)
    if not session_pool and not include_archived:
        console.print(
            f"[dim]对话排行 (按{sort_label}排序): 暂无未归档对话 (加 --all 查看全部历史归档对话)[/dim]"
        )
        if show_footer:
            console.print(_footer_note(report))
        return

    ordered = sort_sessions(session_pool, sort_by)
    shown = ordered[: max(1, top)]

    table = Table(
        title=f"对话排行 Top {len(shown)} / {len(ordered)} (按{sort_label}排序)",
        box=box.ROUNDED,
        header_style="bold cyan",
    )
    table.add_column("#", justify="right", style="dim")
    table.add_column("对话", style="bold cyan", min_width=12, overflow="fold")
    table.add_column("最近活跃", no_wrap=True)
    table.add_column("模型", min_width=12, overflow="fold")
    table.add_column("轮次", justify="right")
    table.add_column("当前上下文", justify="right")
    table.add_column("总计", justify="right", style="bold")
    table.add_column("缓存命中", justify="right")
    if show_cost:
        table.add_column("参考费用", justify="right", style="magenta")

    for idx, sess in enumerate(shown, start=1):
        if sess.is_compacted_pending:
            ctx_cell = Text("已压缩", style="cyan")
        else:
            ctx_style = (
                "bold red"
                if sess.bloat_level == "high"
                else ("yellow" if sess.bloat_level == "warn" else "default")
            )
            ctx_cell = Text(fmt_compact(sess.latest_context), style=ctx_style)
        if include_archived and sess.is_archived:
            name_cell = Text.assemble(_trunc_label(sess.display_name, 18), (" (已归档)", "dim"))
        else:
            name_cell = Text(_trunc_label(sess.display_name, 22))
        row: list[str | Text] = [
            str(idx),
            name_cell,
            fmt_short_dt(sess.last_active_local),
            _format_session_model_label(sess),
            fmt_int(sess.steps),
            ctx_cell,
            fmt_compact(sess.total),
            Text(fmt_pct(sess.cache_hit_rate), style=_hit_rate_style(sess.cache_hit_rate)),
        ]
        if show_cost:
            row.append(fmt_usd(sess.estimated_cost_usd))
        table.add_row(*row)

    console.print(table)
    if show_alias_hint:
        console.print("[dim]提示: agy-usage alias <短UUID> <备注名> 可为对话绑定本地备注名[/dim]")
    if show_footer:
        console.print(_footer_note(report))


def _render_trend_table(
    title: str,
    buckets: list,
    show_cost: bool,
    console: Console,
) -> None:
    max_total = max((b.total for b in buckets), default=0)
    caption = (
        f"注: 柱图以本表峰值总计 ({fmt_compact(max_total)}) 为 100%，仅横向对比各时段相对用量，非额度上限"
        if max_total > 0
        else "注: 本时间段内暂无用量记录"
    )
    table = Table(
        title=title,
        box=box.ROUNDED,
        header_style="bold cyan",
        caption=caption,
        caption_justify="left",
        caption_style="dim",
    )
    table.add_column("时段", style="bold", no_wrap=True)
    table.add_column("轮次", justify="right")
    table.add_column("总计", justify="right", style="bold")
    table.add_column("缓存命中", justify="right")
    table.add_column("用量柱图 (相对峰值)", no_wrap=True)
    if show_cost:
        table.add_column("参考费用", justify="right", style="magenta")

    for b in buckets:
        hit_text = Text(fmt_pct(b.cache_hit_rate), style=_hit_rate_style(b.cache_hit_rate)) if b.steps > 0 else Text("-", style="dim")
        row: list[str | Text] = [
            b.label,
            fmt_int(b.steps),
            fmt_compact(b.total),
            hit_text,
            _make_trend_bar(b.total, max_total, width=16),
        ]
        if show_cost:
            row.append(fmt_usd(b.estimated_cost_usd))
        table.add_row(*row)

    console.print(table)


def _render_alerts_section(
    report: UsageReport,
    limit: int,
    show_cost: bool,
    console: Console,
    window: str = "24h",
    compact_empty: bool = False,
) -> None:
    miss, bloat = filter_alerts_by_window(report, window)
    win_label = ALERT_WINDOW_LABELS.get(window, window)

    if not bloat and not miss:
        hist_bloat = len(report.context_bloat_alerts)
        hist_miss = len(report.cache_miss_alerts)
        if compact_empty:
            console.print(f"[green]健康告警 ({win_label}): 无缓存失效或上下文膨胀[/green]")
            if window != "all" and (hist_bloat > 0 or hist_miss > 0):
                console.print(
                    f"[dim]历史累计共有 {hist_bloat} 个膨胀对话、{hist_miss} 次缓存失效，加 --all 查看全部[/dim]"
                )
        else:
            lines = [
                f"[bold green]{win_label}内未检测到缓存失效或上下文膨胀告警[/bold green]",
                "默认规则: 非首轮上下文 >= 30.0K 且命中率 < 60% 报缓存失效；最新上下文 >= 150.0K 提醒压缩。",
            ]
            if window != "all" and (hist_bloat > 0 or hist_miss > 0):
                lines.append(
                    f"历史累计共有 {hist_bloat} 个膨胀对话、{hist_miss} 次缓存失效，加 [bold]--all[/bold] 查看全部。"
                )
            console.print(Panel("\n".join(lines), title=f"健康告警 ({win_label})", border_style="green"))
        return

    if bloat:
        b_table = Table(
            title=f"上下文膨胀提醒 · {win_label} ({len(bloat)} 个对话)",
            box=box.ROUNDED,
            header_style="bold yellow",
        )
        b_table.add_column("级别", no_wrap=True)
        b_table.add_column("对话", style="bold cyan", min_width=10, overflow="fold")
        b_table.add_column("模型", min_width=12, overflow="fold")
        b_table.add_column("当前上下文", justify="right", no_wrap=True)
        b_table.add_column("最近活跃", no_wrap=True)
        b_table.add_column("建议", overflow="fold")

        for item in bloat:
            badge = Text("过高", style="bold red") if item.level == "high" else Text("偏大", style="bold yellow")
            advice = "建议 /compact 或新开对话" if item.level == "high" else "可考虑 /compact"
            bloat_model = item.latest_model if item.latest_model != "unknown" else item.primary_model
            b_table.add_row(
                badge,
                Text(_trunc_label(item.display_name, 20)),
                fmt_model(bloat_model),
                fmt_compact(item.latest_context),
                fmt_short_dt(item.last_active_local),
                advice,
            )
        console.print(b_table)
        if miss:
            console.print()

    if miss:
        shown_miss = miss[: max(1, limit)]
        m_table = Table(
            title=f"缓存失效告警 · {win_label} (显示最新 {len(shown_miss)} / 共 {len(miss)} 次)",
            box=box.ROUNDED,
            header_style="bold red",
        )
        m_table.add_column("时间", no_wrap=True)
        m_table.add_column("对话", style="bold cyan", min_width=10, overflow="fold")
        m_table.add_column("轮次", justify="right", no_wrap=True)
        m_table.add_column("模型", min_width=12, overflow="fold")
        m_table.add_column("当步上下文", justify="right", no_wrap=True)
        m_table.add_column("未缓存", justify="right", style="red", no_wrap=True)
        m_table.add_column("缓存命中", justify="right", style="red", no_wrap=True)
        if show_cost:
            m_table.add_column("参考费用", justify="right", style="magenta", no_wrap=True)

        for item in shown_miss:
            row: list[str | Text] = [
                fmt_short_dt(item.timestamp_local),
                Text(_trunc_label(item.display_name, 20)),
                f"T{item.planner_turn_index}",
                fmt_model(item.model),
                fmt_compact(item.step_context),
                fmt_compact(item.uncached_input),
                fmt_pct(item.cache_hit_rate),
            ]
            if show_cost:
                row.append(fmt_usd(item.estimated_cost_usd))
            m_table.add_row(*row)
        console.print(m_table)

    if window != "all":
        console.print(f"[dim]提示: 当前告警仅展示{win_label}，加 --all 可查看全部历史[/dim]")


def render_stats(
    report: UsageReport,
    top: int,
    sort_by: str,
    show_cost: bool,
    console: Console,
    show_all: bool = False,
) -> None:
    if report.summary.steps == 0:
        _render_empty_state(report, console)
        return

    render_models(report, show_cost, console, show_footer=False)
    console.print()
    render_sessions(
        report,
        top,
        sort_by,
        show_cost,
        console,
        show_footer=False,
        show_alias_hint=False,
        include_archived=show_all,
    )
    console.print()

    if show_all:
        _render_trend_table(
            "近 5 小时用量趋势 (每 30 分钟 · 本地时间)",
            report.trends_5h,
            show_cost,
            console,
        )
        console.print()
        _render_trend_table(
            "近 7 天用量趋势 (按本地自然日)",
            report.trends_7d,
            show_cost,
            console,
        )
        console.print()
        _render_alerts_section(
            report,
            limit=20,
            show_cost=show_cost,
            console=console,
            window="all",
            compact_empty=True,
        )
    else:
        _render_trend_table(
            "近 7 天用量趋势 (按本地自然日)",
            report.trends_7d,
            show_cost,
            console,
        )
        console.print()
        miss_5h = report.recent_5h_cache_miss_count
        bloat_24h = report.recent_24h_bloat_count
        if miss_5h == 0 and bloat_24h == 0:
            console.print("[green]健康告警: 近 5h 无缓存失效 | 近 24h 无膨胀对话[/green]")
            if report.cache_miss_alerts or report.context_bloat_alerts:
                console.print(
                    f"[dim]历史累计共有 {len(report.context_bloat_alerts)} 个膨胀对话、"
                    f"{len(report.cache_miss_alerts)} 次缓存失效，加 --all 查看完整趋势与告警表[/dim]"
                )
        else:
            console.print(
                f"[yellow]健康告警: 近 5h 缓存失效 {miss_5h} 次 | 近 24h 膨胀对话 {bloat_24h} 个[/yellow]"
                "  [dim](加 --all 查看 5h 分段趋势与完整告警表)[/dim]"
            )

    console.print("[dim]提示: agy-usage alias <短UUID> <备注名> 可为对话绑定本地备注名[/dim]")
    console.print(_footer_note(report))


def build_watch_panel(
    session: SessionStats | None,
    report: UsageReport,
    show_cost: bool,
    interval: float,
    conv_filter: str | None = None,
) -> Group:
    if session is None:
        detail = f"未找到匹配的对话 ({conv_filter})" if conv_filter else "暂未检测到有效对话日志"
        empty_panel = Panel(
            f"[yellow]{detail}[/yellow]\n扫描目录: [cyan]{report.data_dir}[/cyan]\n刷新间隔: {interval:.1f}s (Ctrl+C 退出)",
            title="agy-usage watch",
            border_style="yellow",
        )
        return Group(empty_panel)

    scale_text, ctx_bar, bar_style = _context_scale_parts(
        session.latest_context,
        report.context_high_threshold,
        is_compacted_pending=session.is_compacted_pending,
        warn_threshold=report.context_warn_threshold,
    )
    header = Table.grid(padding=(0, 2))
    header.add_column(style="bold")
    header.add_column()
    header.add_row("监控对话:", _session_heading(session))
    header.add_row("最近活跃:", f"{fmt_short_dt(session.last_active_local)}  |  UUID: {session.conv_id}")
    header.add_row(
        "实时上下文:",
        f"[bold]{scale_text}[/bold]  [{bar_style}]{ctx_bar}[/{bar_style}]  峰值: {fmt_compact(session.peak_context)}",
    )
    summary_line = (
        f"未缓存 {fmt_compact(session.uncached_input)} | 缓存复用 {fmt_compact(session.cache_read)} | "
        f"输出 {fmt_compact(session.output)} | 命中率 {fmt_pct(session.cache_hit_rate)}"
    )
    if show_cost:
        summary_line += f" | 参考费用 {fmt_usd(session.estimated_cost_usd)}"
    header.add_row("累计用量:", summary_line)
    header.add_row("上下文状态:", _bloat_badge(session.bloat_level))

    display_steps = session.recent_steps[-8:]
    steps_table = Table(
        title=f"最近 {len(display_steps)} 轮变化",
        box=box.SIMPLE_HEAVY,
        header_style="bold cyan",
    )
    steps_table.add_column("轮次", justify="right")
    steps_table.add_column("时间", no_wrap=True)
    steps_table.add_column("上下文", justify="right")
    steps_table.add_column("本步变化", justify="right")
    steps_table.add_column("未缓存", justify="right")
    steps_table.add_column("输出", justify="right")
    steps_table.add_column("缓存命中", justify="right")

    focus_model = _session_effective_model(session)
    for st in display_steps:
        rate = float(st["cache_hit_rate"])
        turn_label = f"T{st['planner_turn_index']}"
        step_model = str(st["model"])
        if step_model != focus_model:
            turn_label += f" ({fmt_model(step_model)})"
        steps_table.add_row(
            turn_label,
            fmt_time_hm(str(st["timestamp_local"])),
            fmt_compact(int(st["step_context"])),
            fmt_delta(st.get("context_delta")),
            fmt_compact(int(st["uncached_input"])),
            fmt_compact(int(st["output"])),
            Text(fmt_pct(rate), style=_hit_rate_style(rate)),
        )

    footer = Text(
        f"刷新时间: {fmt_time_hm(report.generated_at_local)} | 间隔: {interval:.1f}s | 按 Ctrl+C 退出 (纯本地只读)",
        style="dim",
    )
    return Group(
        Panel(Group(header, steps_table), title="agy-usage watch 实时上下文监控", border_style="green"),
        footer,
    )
