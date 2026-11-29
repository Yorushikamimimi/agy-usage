"""Pure aggregation, local timezone bucketing, cost estimation, and Pro alerts."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path

from agy_usage.config import (
    AppConfig,
    ModelPrice,
    Thresholds,
    resolve_alias,
    resolve_model_context_window,
    resolve_model_price,
)
from agy_usage.parser import ParseResult, StepRecord

WEEKDAY_ZH: tuple[str, ...] = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


@dataclass(slots=True)
class TokenStats:
    """Aggregated token counters and optional reference API cost."""

    steps: int = 0
    uncached_input: int = 0
    cache_read: int = 0
    output: int = 0
    total: int = 0
    cache_hit_rate: float = 0.0
    estimated_cost_usd: float = 0.0
    cache_saved_usd: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class ModelStats:
    """Per-model token breakdown."""

    model: str
    conversations: int
    steps: int
    uncached_input: int
    cache_read: int
    output: int
    total: int
    cache_hit_rate: float
    estimated_cost_usd: float
    cache_saved_usd: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class SessionStats:
    """Per-conversation metadata, context metrics, and recent turn trace."""

    conv_id: str
    short_id: str
    alias: str | None
    display_name: str
    primary_model: str
    models: list[str]
    steps: int
    latest_context: int
    peak_context: int
    latest_cache_hit_rate: float
    last_active_local: str
    last_active_ts: float
    uncached_input: int
    cache_read: int
    output: int
    total: int
    cache_hit_rate: float
    estimated_cost_usd: float
    cache_saved_usd: float
    bloat_level: str
    recent_steps: list[dict[str, object]] = field(default_factory=list)
    title: str | None = None
    is_compacted_pending: bool = False
    last_checkpoint_local: str | None = None
    model_context_window: int | None = None
    latest_model: str = "unknown"
    is_archived: bool = False
    # Last CONTEXT_TRACE_TURNS turns as compact [planner_turn_index, step_context, is_cache_miss(0/1)]
    context_trace: list[list[int]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class TrendBucket:
    """Time-bucketed token usage summary."""

    label: str
    start_local: str
    end_local: str
    steps: int
    uncached_input: int
    cache_read: int
    output: int
    total: int
    cache_hit_rate: float
    estimated_cost_usd: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class CacheMissAlert:
    """Alert for a non-first turn with large context and low cache hit rate."""

    conv_id: str
    short_id: str
    display_name: str
    step_index: int
    planner_turn_index: int
    timestamp_local: str
    model: str
    step_context: int
    uncached_input: int
    cache_read: int
    cache_hit_rate: float
    estimated_cost_usd: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class ContextBloatAlert:
    """Alert for an active/recent conversation whose latest context exceeds threshold."""

    conv_id: str
    short_id: str
    display_name: str
    level: str
    latest_context: int
    peak_context: int
    primary_model: str
    last_active_local: str
    latest_model: str = "unknown"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class Pace5hStats:
    """Personal rolling 5h usage pace benchmarked against 7-day active history or budget."""

    current_tokens: int
    current_uncached: int
    mode: str
    level: str
    label: str
    budget_tokens: int | None
    history_sample_count: int
    history_median_tokens: int
    history_p75_tokens: int
    history_peak_tokens: int
    ratio_to_median: float | None
    ratio_to_peak: float | None
    ratio_to_budget: float | None
    bar_ratio: float
    detail_text: str
    disclaimer: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _default_pace_5h() -> Pace5hStats:
    return Pace5hStats(
        current_tokens=0,
        current_uncached=0,
        mode="insufficient",
        level="insufficient",
        label="样本积累中",
        budget_tokens=None,
        history_sample_count=0,
        history_median_tokens=0,
        history_p75_tokens=0,
        history_peak_tokens=0,
        ratio_to_median=None,
        ratio_to_peak=None,
        ratio_to_budget=None,
        bar_ratio=0.0,
        detail_text="近 7 天活跃时段较少 (0 个)，积累后自动生成个人节奏",
        disclaimer="基于近 7 天个人活跃 5h 节奏估算，非官方剩余额度",
    )


@dataclass(slots=True)
class UsageReport:
    """Complete computed report shared across CLI subcommands and JSON output."""

    generated_at_local: str
    data_dir: str
    files_scanned: int
    total_conversations: int
    skipped_lines: int
    unreadable_files: int
    summary: TokenStats
    rolling_5h: TokenStats
    last_7d: TokenStats
    active_session: SessionStats | None
    models: list[ModelStats]
    sessions: list[SessionStats]
    trends_5h: list[TrendBucket]
    trends_7d: list[TrendBucket]
    cache_miss_alerts: list[CacheMissAlert]
    context_bloat_alerts: list[ContextBloatAlert]
    context_high_threshold: int = 250_000
    recent_5h_cache_miss_count: int = 0
    recent_24h_bloat_count: int = 0
    context_warn_threshold: int = 150_000
    pace_5h: Pace5hStats = field(default_factory=_default_pace_5h)
    # 7 local days (same order as trends_7d) x 24 local hours of total tokens
    hourly_7d: list[list[int]] = field(default_factory=list)

    def to_dict(self, include_cost: bool = True) -> dict[str, object]:
        payload = asdict(self)
        if not include_cost:
            _strip_cost_fields(payload)
        return payload


def _strip_cost_fields(obj: object) -> None:
    if isinstance(obj, dict):
        obj.pop("estimated_cost_usd", None)
        obj.pop("cache_saved_usd", None)
        for v in obj.values():
            _strip_cost_fields(v)
    elif isinstance(obj, list):
        for item in obj:
            _strip_cost_fields(item)


class _Accumulator:
    """Internal helper to avoid repeating token + cost summation logic."""

    __slots__ = (
        "steps",
        "uncached_input",
        "cache_read",
        "output",
        "estimated_cost_usd",
        "cache_saved_usd",
    )

    def __init__(self) -> None:
        self.steps = 0
        self.uncached_input = 0
        self.cache_read = 0
        self.output = 0
        self.estimated_cost_usd = 0.0
        self.cache_saved_usd = 0.0

    def add(self, rec: StepRecord, step_cost: float, step_saved: float) -> None:
        self.steps += 1
        self.uncached_input += rec.uncached_input
        self.cache_read += rec.cache_read
        self.output += rec.output
        self.estimated_cost_usd += step_cost
        self.cache_saved_usd += step_saved

    @property
    def total(self) -> int:
        return self.uncached_input + self.cache_read + self.output

    @property
    def cache_hit_rate(self) -> float:
        denom = self.uncached_input + self.cache_read
        return (self.cache_read / denom) if denom > 0 else 0.0

    def to_token_stats(self) -> TokenStats:
        return TokenStats(
            steps=self.steps,
            uncached_input=self.uncached_input,
            cache_read=self.cache_read,
            output=self.output,
            total=self.total,
            cache_hit_rate=self.cache_hit_rate,
            estimated_cost_usd=round(self.estimated_cost_usd, 6),
            cache_saved_usd=round(self.cache_saved_usd, 6),
        )


def _compute_step_cost(rec: StepRecord, price: ModelPrice) -> tuple[float, float]:
    cost = (
        rec.uncached_input * price.uncached_input_per_1m
        + rec.cache_read * price.cache_read_per_1m
        + rec.output * price.output_per_1m
    ) / 1_000_000.0
    saved = (
        rec.cache_read * max(0.0, price.uncached_input_per_1m - price.cache_read_per_1m)
    ) / 1_000_000.0
    return cost, saved


def _resolve_local_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now().astimezone()
    if now.tzinfo is None:
        local_tz = datetime.now().astimezone().tzinfo
        return now.replace(tzinfo=local_tz)
    return now


def _pick_primary_model(records: list[StepRecord]) -> str:
    counts: Counter[str] = Counter()
    latest_ts: dict[str, float] = {}
    for rec in records:
        if rec.model != "unknown":
            counts[rec.model] += 1
            ts = rec.created_at.timestamp()
            if ts >= latest_ts.get(rec.model, -1.0):
                latest_ts[rec.model] = ts
    if not counts:
        return "unknown"
    return max(counts, key=lambda m: (counts[m], latest_ts[m], m))


def _pick_latest_model(ordered: list[StepRecord]) -> str:
    """Return the most recent non-unknown model from chronologically ordered records."""
    for rec in reversed(ordered):
        if rec.model != "unknown":
            return rec.model
    return "unknown"


def _normalize_title(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned or None


def _format_display_name(conv_id: str, alias: str | None, title: str | None = None) -> str:
    if alias and alias.strip():
        return alias.strip()
    clean_title = _normalize_title(title)
    if clean_title is not None:
        return clean_title
    return conv_id[:8]


def sort_sessions(sessions: list[SessionStats], sort_by: str) -> list[SessionStats]:
    """Return a newly sorted list of sessions by the chosen metric."""
    key_map = {
        "total": lambda s: (s.total, s.last_active_ts),
        "uncached": lambda s: (s.uncached_input, s.last_active_ts),
        "context": lambda s: (s.latest_context, s.peak_context, s.last_active_ts),
        "recent": lambda s: (s.last_active_ts, s.total),
        "cost": lambda s: (s.estimated_cost_usd, s.total),
    }
    key_fn = key_map.get(sort_by, key_map["total"])
    return sorted(sessions, key=key_fn, reverse=True)


def _fmt_pace_tokens(value: int) -> str:
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if abs_val < 1_000:
        return f"{value}"
    if abs_val < 1_000_000:
        return f"{sign}{abs_val / 1_000:.1f}K"
    if abs_val < 1_000_000_000:
        return f"{sign}{abs_val / 1_000_000:.2f}M"
    return f"{sign}{abs_val / 1_000_000_000:.2f}B"


def _percentile_int(sorted_vals: list[int], q: float) -> int:
    if not sorted_vals:
        return 0
    pos = (len(sorted_vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac)


def _compute_pace_5h(
    current_tokens: int,
    current_uncached: int,
    non_zero_windows: list[int],
    distinct_active_blocks: int,
    budget_tokens: int | None,
) -> Pace5hStats:
    sorted_wins = sorted(non_zero_windows)
    history_sample_count = len(sorted_wins)
    history_median_tokens = _percentile_int(sorted_wins, 0.5)
    history_p75_tokens = _percentile_int(sorted_wins, 0.75)
    history_peak_tokens = max(sorted_wins[-1], current_tokens) if sorted_wins else current_tokens

    ratio_to_median: float | None = None
    ratio_to_peak: float | None = None
    ratio_to_budget: float | None = None

    if budget_tokens is not None and budget_tokens > 0:
        if history_median_tokens > 0:
            ratio_to_median = round(current_tokens / history_median_tokens, 2)
        if history_peak_tokens > 0:
            ratio_to_peak = round(current_tokens / history_peak_tokens, 4)
        ratio_to_budget = round(current_tokens / budget_tokens, 4)
        bar_ratio = round(min(1.0, current_tokens / budget_tokens), 4)
        if ratio_to_budget >= 1.0:
            level, label = "peak", "超出预算"
        elif ratio_to_budget >= 0.80:
            level, label = "high", "接近预算"
        elif ratio_to_budget >= 0.45:
            level, label = "normal", "常规节奏"
        else:
            level, label = "low", "轻松"
        detail_text = (
            f"已达个人 5h 预算 {round(ratio_to_budget * 100)}% (预算 {_fmt_pace_tokens(budget_tokens)})"
        )
        return Pace5hStats(
            current_tokens=current_tokens,
            current_uncached=current_uncached,
            mode="budget",
            level=level,
            label=label,
            budget_tokens=budget_tokens,
            history_sample_count=history_sample_count,
            history_median_tokens=history_median_tokens,
            history_p75_tokens=history_p75_tokens,
            history_peak_tokens=history_peak_tokens,
            ratio_to_median=ratio_to_median,
            ratio_to_peak=ratio_to_peak,
            ratio_to_budget=ratio_to_budget,
            bar_ratio=bar_ratio,
            detail_text=detail_text,
            disclaimer="基于本地个人 5h 预算线估算，非官方剩余额度",
        )

    if distinct_active_blocks >= 3 and history_median_tokens > 0 and history_peak_tokens > 0:
        ratio_to_median = round(current_tokens / history_median_tokens, 2)
        ratio_to_peak = round(current_tokens / history_peak_tokens, 4)
        bar_ratio = round(min(1.0, current_tokens / history_peak_tokens), 4)
        if current_tokens == 0:
            level, label = "low", "轻松"
            detail_text = f"近 5h 暂无用量 · 平时中位数 {_fmt_pace_tokens(history_median_tokens)}"
        else:
            if ratio_to_peak >= 0.999 and current_tokens > history_median_tokens:
                level, label = "peak", "刷新近7天峰值"
            elif ratio_to_peak >= 0.90:
                level, label = "peak", "接近峰值"
            elif ratio_to_median >= 1.30 or ratio_to_peak >= 0.70:
                level, label = "high", "高强度"
            elif ratio_to_median >= 0.70:
                level, label = "normal", "常规节奏"
            else:
                level, label = "low", "轻松"
            detail_text = (
                f"平时中位数的 {ratio_to_median:.1f}× · 近 7 天峰值的 {round(ratio_to_peak * 100)}%"
            )
        return Pace5hStats(
            current_tokens=current_tokens,
            current_uncached=current_uncached,
            mode="history",
            level=level,
            label=label,
            budget_tokens=None,
            history_sample_count=history_sample_count,
            history_median_tokens=history_median_tokens,
            history_p75_tokens=history_p75_tokens,
            history_peak_tokens=history_peak_tokens,
            ratio_to_median=ratio_to_median,
            ratio_to_peak=ratio_to_peak,
            ratio_to_budget=None,
            bar_ratio=bar_ratio,
            detail_text=detail_text,
            disclaimer="基于近 7 天个人活跃 5h 节奏估算，非官方剩余额度",
        )

    return Pace5hStats(
        current_tokens=current_tokens,
        current_uncached=current_uncached,
        mode="insufficient",
        level="insufficient",
        label="样本积累中",
        budget_tokens=None,
        history_sample_count=history_sample_count,
        history_median_tokens=history_median_tokens,
        history_p75_tokens=history_p75_tokens,
        history_peak_tokens=history_peak_tokens,
        ratio_to_median=None,
        ratio_to_peak=None,
        ratio_to_budget=None,
        bar_ratio=0.0,
        detail_text=f"近 7 天活跃时段较少 ({distinct_active_blocks} 个)，积累后自动生成个人节奏",
        disclaimer="基于近 7 天个人活跃 5h 节奏估算，非官方剩余额度",
    )


CONTEXT_TRACE_TURNS = 20


def _is_cache_miss(rec: StepRecord, thresholds: Thresholds) -> bool:
    """Same rule as cache-miss alerts: a non-first turn with a big context that mostly missed cache."""
    return (
        rec.planner_turn_index >= 2
        and rec.step_context >= thresholds.cache_miss_min_context
        and rec.cache_hit_rate < thresholds.cache_miss_max_hit_rate
    )


def build_usage_report(
    parse_result: ParseResult,
    config: AppConfig,
    data_dir: Path,
    now: datetime | None = None,
) -> UsageReport:
    """Compute full usage summary, model/session breakdowns, local trends, and alerts."""
    local_now = _resolve_local_now(now)
    local_tz = local_now.tzinfo
    assert local_tz is not None

    price_cache: dict[str, ModelPrice] = {}

    def get_price(model: str) -> ModelPrice:
        if model not in price_cache:
            price_cache[model] = resolve_model_price(model, config.pricing)
        return price_cache[model]

    summary_acc = _Accumulator()
    rolling_5h_acc = _Accumulator()
    last_7d_acc = _Accumulator()

    # 5h window: (local_now - 5h, local_now] partitioned into ten 30-min buckets (b_start, b_end]
    win_5h_start = local_now - timedelta(hours=5)
    buckets_5h_bounds: list[tuple[datetime, datetime, _Accumulator]] = []
    for i in range(10):
        b_start = win_5h_start + timedelta(minutes=30 * i)
        b_end = win_5h_start + timedelta(minutes=30 * (i + 1))
        buckets_5h_bounds.append((b_start, b_end, _Accumulator()))

    # 7d window: 7 local calendar days [today - 6d .. today]
    today_local = local_now.date()
    start_7d_day = today_local - timedelta(days=6)
    buckets_7d_bounds: list[tuple[datetime, datetime, str, _Accumulator]] = []
    for i in range(7):
        day = start_7d_day + timedelta(days=i)
        d_start = datetime.combine(day, time.min, tzinfo=local_tz)
        d_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=local_tz)
        label = f"{day.isoformat()} ({WEEKDAY_ZH[day.weekday()]})"
        buckets_7d_bounds.append((d_start, d_end, label, _Accumulator()))

    hourly_7d = [[0] * 24 for _ in range(7)]

    # Rolling 7d half-hour bins (336 * 30m = 7d) for personal 5h pace estimation
    win_7d_rolling_start = local_now - timedelta(days=7)
    bins_30m = [0] * 336

    model_accs: dict[str, _Accumulator] = defaultdict(_Accumulator)
    model_convs: dict[str, set[str]] = defaultdict(set)
    session_records: dict[str, list[StepRecord]] = defaultdict(list)

    miss_alerts_raw: list[tuple[datetime, CacheMissAlert]] = []
    thresholds = config.thresholds

    for rec in parse_result.records:
        price = get_price(rec.model)
        step_cost, step_saved = _compute_step_cost(rec, price)
        ts_local = rec.created_at.astimezone(local_tz)

        summary_acc.add(rec, step_cost, step_saved)
        model_accs[rec.model].add(rec, step_cost, step_saved)
        model_convs[rec.model].add(rec.conv_id)
        session_records[rec.conv_id].append(rec)

        if win_7d_rolling_start < ts_local <= local_now:
            bin_idx = min(
                335,
                max(
                    0,
                    int(
                        (ts_local - win_7d_rolling_start - timedelta(microseconds=1)).total_seconds()
                        // 1800
                    ),
                ),
            )
            bins_30m[bin_idx] += rec.step_total

        if win_5h_start < ts_local <= local_now:
            rolling_5h_acc.add(rec, step_cost, step_saved)
            for b_start, b_end, b_acc in buckets_5h_bounds:
                if b_start < ts_local <= b_end:
                    b_acc.add(rec, step_cost, step_saved)
                    break

        if buckets_7d_bounds[0][0] <= ts_local < buckets_7d_bounds[-1][1]:
            last_7d_acc.add(rec, step_cost, step_saved)
            for d_start, d_end, _, d_acc in buckets_7d_bounds:
                if d_start <= ts_local < d_end:
                    d_acc.add(rec, step_cost, step_saved)
                    break
            day_idx = (ts_local.date() - start_7d_day).days
            if 0 <= day_idx < 7:
                hourly_7d[day_idx][ts_local.hour] += rec.step_total

        if rec.conv_id not in parse_result.archived_conv_ids and _is_cache_miss(rec, thresholds):
            alias = resolve_alias(rec.conv_id, config.aliases)
            title = _normalize_title(parse_result.titles.get(rec.conv_id))
            miss_alerts_raw.append(
                (
                    ts_local,
                    CacheMissAlert(
                        conv_id=rec.conv_id,
                        short_id=rec.conv_id[:8],
                        display_name=_format_display_name(rec.conv_id, alias, title),
                        step_index=rec.step_index,
                        planner_turn_index=rec.planner_turn_index,
                        timestamp_local=ts_local.isoformat(timespec="seconds"),
                        model=rec.model,
                        step_context=rec.step_context,
                        uncached_input=rec.uncached_input,
                        cache_read=rec.cache_read,
                        cache_hit_rate=rec.cache_hit_rate,
                        estimated_cost_usd=round(step_cost, 6),
                    ),
                )
            )

    models_list: list[ModelStats] = []
    for model_name, acc in model_accs.items():
        stats = acc.to_token_stats()
        models_list.append(
            ModelStats(
                model=model_name,
                conversations=len(model_convs[model_name]),
                steps=stats.steps,
                uncached_input=stats.uncached_input,
                cache_read=stats.cache_read,
                output=stats.output,
                total=stats.total,
                cache_hit_rate=stats.cache_hit_rate,
                estimated_cost_usd=stats.estimated_cost_usd,
                cache_saved_usd=stats.cache_saved_usd,
            )
        )
    models_list.sort(key=lambda m: (m.total, m.steps, m.model), reverse=True)

    sessions_list: list[SessionStats] = []
    bloat_alerts: list[ContextBloatAlert] = []
    for conv_id, recs in session_records.items():
        ordered = sorted(recs, key=lambda r: (r.created_at, r.step_index, r.planner_turn_index))
        s_acc = _Accumulator()
        s_model_totals: Counter[str] = Counter()
        peak_ctx = 0
        for rec in ordered:
            p = get_price(rec.model)
            c, sv = _compute_step_cost(rec, p)
            s_acc.add(rec, c, sv)
            s_model_totals[rec.model] += rec.step_total
            if rec.step_context > peak_ctx:
                peak_ctx = rec.step_context

        last_rec = ordered[-1]
        latest_cp = parse_result.latest_checkpoints.get(conv_id)
        is_compacted_pending = (
            latest_cp is not None
            and (latest_cp.created_at, latest_cp.step_index)
            > (last_rec.created_at, last_rec.step_index)
        )
        last_checkpoint_local = (
            latest_cp.created_at.astimezone(local_tz).isoformat(timespec="seconds")
            if latest_cp is not None
            else None
        )
        effective_last_utc = (
            latest_cp.created_at
            if is_compacted_pending
            and latest_cp is not None
            and latest_cp.created_at > last_rec.created_at
            else last_rec.created_at
        )
        last_local = effective_last_utc.astimezone(local_tz)
        latest_ctx = last_rec.step_context
        alias = resolve_alias(conv_id, config.aliases)
        title = _normalize_title(parse_result.titles.get(conv_id))
        display_name = _format_display_name(conv_id, alias, title)
        is_archived = conv_id in parse_result.archived_conv_ids
        primary_model = _pick_primary_model(ordered)
        latest_model = _pick_latest_model(ordered)
        model_context_window = resolve_model_context_window(
            latest_model, config.model_context_windows
        )
        distinct_models = [m for m, _ in sorted(s_model_totals.items(), key=lambda kv: (-kv[1], kv[0]))]

        if is_compacted_pending:
            bloat_level = "compacted"
        elif latest_ctx >= thresholds.context_high:
            bloat_level = "high"
        elif latest_ctx >= thresholds.context_warn:
            bloat_level = "warn"
        else:
            bloat_level = "none"

        deltas: list[int | None] = []
        prev_ctx: int | None = None
        for r in ordered:
            deltas.append(None if prev_ctx is None else r.step_context - prev_ctx)
            prev_ctx = r.step_context

        recent_steps = [
            {
                "step_index": r.step_index,
                "planner_turn_index": r.planner_turn_index,
                "timestamp_local": r.created_at.astimezone(local_tz).isoformat(timespec="seconds"),
                "model": r.model,
                "step_context": r.step_context,
                "context_delta": delta,
                "uncached_input": r.uncached_input,
                "cache_read": r.cache_read,
                "output": r.output,
                "cache_hit_rate": r.cache_hit_rate,
            }
            for r, delta in list(zip(ordered, deltas))[-10:]
        ]
        context_trace = [
            [r.planner_turn_index, r.step_context, 1 if _is_cache_miss(r, thresholds) else 0]
            for r in ordered[-CONTEXT_TRACE_TURNS:]
        ]

        s_stats = s_acc.to_token_stats()
        session_obj = SessionStats(
            conv_id=conv_id,
            short_id=conv_id[:8],
            alias=alias,
            display_name=display_name,
            primary_model=primary_model,
            models=distinct_models,
            steps=s_stats.steps,
            latest_context=latest_ctx,
            peak_context=peak_ctx,
            latest_cache_hit_rate=last_rec.cache_hit_rate,
            last_active_local=last_local.isoformat(timespec="seconds"),
            last_active_ts=effective_last_utc.timestamp(),
            uncached_input=s_stats.uncached_input,
            cache_read=s_stats.cache_read,
            output=s_stats.output,
            total=s_stats.total,
            cache_hit_rate=s_stats.cache_hit_rate,
            estimated_cost_usd=s_stats.estimated_cost_usd,
            cache_saved_usd=s_stats.cache_saved_usd,
            bloat_level=bloat_level,
            recent_steps=recent_steps,
            title=title,
            is_compacted_pending=is_compacted_pending,
            last_checkpoint_local=last_checkpoint_local,
            model_context_window=model_context_window,
            latest_model=latest_model,
            is_archived=is_archived,
            context_trace=context_trace,
        )
        sessions_list.append(session_obj)

        if bloat_level in ("warn", "high") and not is_archived:
            bloat_alerts.append(
                ContextBloatAlert(
                    conv_id=conv_id,
                    short_id=conv_id[:8],
                    display_name=display_name,
                    level=bloat_level,
                    latest_context=latest_ctx,
                    peak_context=peak_ctx,
                    primary_model=primary_model,
                    last_active_local=session_obj.last_active_local,
                    latest_model=latest_model,
                )
            )

    sessions_list = sort_sessions(sessions_list, "total")
    unarchived_sessions = [s for s in sessions_list if not s.is_archived]
    active_session: SessionStats | None = None
    if unarchived_sessions:
        active_session = max(
            unarchived_sessions,
            key=lambda s: (s.last_active_ts, parse_result.conversation_mtimes.get(s.conv_id, 0.0)),
        )

    trends_5h = [
        TrendBucket(
            label=f"{b_start.strftime('%H:%M')}–{b_end.strftime('%H:%M')}",
            start_local=b_start.isoformat(timespec="seconds"),
            end_local=b_end.isoformat(timespec="seconds"),
            steps=acc.steps,
            uncached_input=acc.uncached_input,
            cache_read=acc.cache_read,
            output=acc.output,
            total=acc.total,
            cache_hit_rate=acc.cache_hit_rate,
            estimated_cost_usd=round(acc.estimated_cost_usd, 6),
        )
        for b_start, b_end, acc in buckets_5h_bounds
    ]

    trends_7d = [
        TrendBucket(
            label=label,
            start_local=d_start.isoformat(timespec="seconds"),
            end_local=d_end.isoformat(timespec="seconds"),
            steps=acc.steps,
            uncached_input=acc.uncached_input,
            cache_read=acc.cache_read,
            output=acc.output,
            total=acc.total,
            cache_hit_rate=acc.cache_hit_rate,
            estimated_cost_usd=round(acc.estimated_cost_usd, 6),
        )
        for d_start, d_end, label, acc in buckets_7d_bounds
    ]

    miss_alerts_raw.sort(key=lambda item: (item[0], item[1].step_index), reverse=True)
    cache_miss_alerts = [item[1] for item in miss_alerts_raw]
    bloat_alerts.sort(key=lambda a: (a.latest_context, a.peak_context), reverse=True)

    win_24h_start = local_now - timedelta(hours=24)
    recent_5h_miss = sum(1 for ts_l, _ in miss_alerts_raw if win_5h_start < ts_l <= local_now)
    recent_24h_bloat = sum(
        1
        for a in bloat_alerts
        if win_24h_start <= datetime.fromisoformat(a.last_active_local) <= local_now
    )

    window_totals = [sum(bins_30m[end - 9 : end + 1]) for end in range(9, 336)]
    non_zero_windows = [w for w in window_totals if w > 0]
    distinct_active_blocks = sum(1 for i in range(0, 336, 10) if sum(bins_30m[i : i + 10]) > 0)
    rolling_5h_stats = rolling_5h_acc.to_token_stats()
    pace_5h = _compute_pace_5h(
        current_tokens=rolling_5h_stats.total,
        current_uncached=rolling_5h_stats.uncached_input,
        non_zero_windows=non_zero_windows,
        distinct_active_blocks=distinct_active_blocks,
        budget_tokens=thresholds.personal_5h_budget_tokens,
    )

    return UsageReport(
        generated_at_local=local_now.isoformat(timespec="seconds"),
        data_dir=str(data_dir.expanduser()),
        files_scanned=parse_result.file_count,
        total_conversations=len(sessions_list),
        skipped_lines=parse_result.skipped_lines,
        unreadable_files=parse_result.unreadable_files,
        summary=summary_acc.to_token_stats(),
        rolling_5h=rolling_5h_stats,
        last_7d=last_7d_acc.to_token_stats(),
        active_session=active_session,
        models=models_list,
        sessions=sessions_list,
        trends_5h=trends_5h,
        trends_7d=trends_7d,
        cache_miss_alerts=cache_miss_alerts,
        context_bloat_alerts=bloat_alerts,
        context_high_threshold=thresholds.context_high,
        recent_5h_cache_miss_count=recent_5h_miss,
        recent_24h_bloat_count=recent_24h_bloat,
        context_warn_threshold=thresholds.context_warn,
        pace_5h=pace_5h,
        hourly_7d=hourly_7d,
    )


def filter_alerts_by_window(
    report: UsageReport, window: str
) -> tuple[list[CacheMissAlert], list[ContextBloatAlert]]:
    """Filter cache miss and context bloat alerts by '5h', '24h', '7d', or 'all'."""
    if window == "all":
        return list(report.cache_miss_alerts), list(report.context_bloat_alerts)

    ref_now = datetime.fromisoformat(report.generated_at_local)
    deltas = {"5h": timedelta(hours=5), "24h": timedelta(hours=24), "7d": timedelta(days=7)}
    delta = deltas.get(window, timedelta(days=7))
    cutoff = ref_now - delta
    use_strict = window == "5h"

    def _in_window(ts_iso: str) -> bool:
        ts = datetime.fromisoformat(ts_iso)
        return (cutoff < ts <= ref_now) if use_strict else (cutoff <= ts <= ref_now)

    filtered_miss = [a for a in report.cache_miss_alerts if _in_window(a.timestamp_local)]
    filtered_bloat = [a for a in report.context_bloat_alerts if _in_window(a.last_active_local)]
    return filtered_miss, filtered_bloat
