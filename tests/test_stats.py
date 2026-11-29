"""Unit tests for token formulas, local timezone bucketing, alerts, pricing, and aliases."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agy_usage.config import (
    AppConfig,
    ModelPrice,
    default_config,
    load_config,
    resolve_alias,
    resolve_model_context_window,
    resolve_model_price,
)
from agy_usage.parser import CheckpointInfo, ParseResult, StepRecord
from agy_usage.stats import build_usage_report, filter_alerts_by_window

TZ_PLUS_8 = timezone(timedelta(hours=8))


def _rec(
    conv_id: str,
    step_index: int,
    turn: int,
    created_utc: datetime,
    model: str,
    uncached: int,
    cache_read: int,
    output: int,
) -> StepRecord:
    return StepRecord(
        conv_id=conv_id,
        step_index=step_index,
        planner_turn_index=turn,
        status="DONE",
        created_at=created_utc.astimezone(timezone.utc),
        model=model,
        uncached_input=uncached,
        cache_read=cache_read,
        output=output,
    )


def test_step_context_and_hit_rate_and_unknown_model_totals() -> None:
    now = datetime(2026, 11, 22, 18, 0, 0, tzinfo=TZ_PLUS_8)
    r1 = _rec("conv1111aaaa", 1, 1, datetime(2026, 11, 22, 9, 0, 0, tzinfo=timezone.utc), "unknown", 10_000, 0, 500)
    r2 = _rec("conv1111aaaa", 4, 2, datetime(2026, 11, 22, 9, 30, 0, tzinfo=timezone.utc), "gemini-4-neon-medium", 5_000, 20_000, 300)

    assert r1.step_context == 10_000
    assert r2.step_context == 25_000
    assert r2.cache_hit_rate == pytest.approx(0.8)

    pr = ParseResult(records=[r1, r2], file_count=1, conversation_mtimes={"conv1111aaaa": 100.0})
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    assert report.summary.steps == 2
    assert report.summary.uncached_input == 15_000
    assert report.summary.cache_read == 20_000
    assert report.summary.output == 800
    assert report.summary.total == 35_800
    assert report.summary.cache_hit_rate == pytest.approx(20_000 / 35_000)

    by_model = {m.model: m for m in report.models}
    assert set(by_model) == {"unknown", "gemini-4-neon-medium"}
    assert by_model["unknown"].total == 10_500
    assert by_model["gemini-4-neon-medium"].total == 25_300


def test_utc_to_local_tz_bucketing_and_window_consistency() -> None:
    # Local time: 2026-11-23 02:00:00+08:00
    # 5h window: (2026-11-22 21:00+08, 2026-11-23 02:00+08]
    # 7d days: 2026-11-17 .. 2026-11-23
    now = datetime(2026, 11, 23, 2, 0, 0, tzinfo=TZ_PLUS_8)

    # 16:30Z on 2026-11-22 is 00:30+08 on 2026-11-23 (crosses UTC midnight!)
    r_after_local_midnight = _rec(
        "c1", 1, 1, datetime(2026, 11, 22, 16, 30, 0, tzinfo=timezone.utc), "gemini-4-neon-high", 1_000, 3_000, 200
    )
    # 14:00Z on 2026-11-22 is 22:00+08 on 2026-11-22 (inside 5h, on previous local calendar day)
    r_prev_day_in_5h = _rec(
        "c1", 2, 2, datetime(2026, 11, 22, 14, 0, 0, tzinfo=timezone.utc), "gemini-4-neon-high", 500, 1_500, 100
    )
    # 2026-11-20 10:00Z is 18:00+08 on 2026-11-20 (inside 7d, outside 5h)
    r_3d_ago = _rec(
        "c1", 3, 3, datetime(2026, 11, 20, 10, 0, 0, tzinfo=timezone.utc), "gemini-4-neon-high", 2_000, 0, 100
    )
    # 2026-11-10 10:00Z (outside 7d)
    r_old = _rec(
        "c1", 4, 4, datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc), "gemini-4-neon-high", 9_000, 0, 100
    )

    pr = ParseResult(
        records=[r_after_local_midnight, r_prev_day_in_5h, r_3d_ago, r_old],
        file_count=1,
        conversation_mtimes={"c1": 200.0},
    )
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    assert len(report.trends_5h) == 10
    assert len(report.trends_7d) == 7

    assert report.rolling_5h.steps == 2
    assert report.rolling_5h.total == sum(b.total for b in report.trends_5h)
    assert report.rolling_5h.uncached_input == sum(b.uncached_input for b in report.trends_5h)

    assert report.last_7d.steps == 3
    assert report.last_7d.total == sum(b.total for b in report.trends_7d)

    by_day = {b.label[:10]: b for b in report.trends_7d}
    assert by_day["2026-11-23"].total == 4_200
    assert by_day["2026-11-22"].total == 2_100
    assert by_day["2026-11-20"].total == 2_100


def test_cache_miss_and_context_bloat_alert_rules() -> None:
    now = datetime(2026, 11, 23, 0, 0, 0, tzinfo=TZ_PLUS_8)
    base_t = datetime(2026, 11, 22, 15, 0, 0, tzinfo=timezone.utc)

    # c_miss: turn 1 cold start (50K, 0% hit -> must NOT alert);
    # turn 2 (35K, 20% hit -> MUST alert);
    # turn 3 (20K, 10% hit -> below 30K, must NOT alert);
    # turn 4 (50K, 80% hit -> >=60% hit, must NOT alert).
    recs = [
        _rec("c_miss_0001", 1, 1, base_t, "gemini-4-neon-medium", 50_000, 0, 100),
        _rec("c_miss_0001", 2, 2, base_t + timedelta(minutes=1), "gemini-4-neon-medium", 28_000, 7_000, 100),
        _rec("c_miss_0001", 3, 3, base_t + timedelta(minutes=2), "gemini-4-neon-medium", 18_000, 2_000, 100),
        _rec("c_miss_0001", 4, 4, base_t + timedelta(minutes=3), "gemini-4-neon-medium", 10_000, 40_000, 100),
        # Bloat levels: <150K none, 160K warn, 260K high
        _rec("c_ok_0002", 1, 1, base_t, "gemini-4-neon-low", 10_000, 130_000, 100),
        _rec("c_warn_0003", 1, 1, base_t, "gemini-4-neon-medium", 10_000, 150_000, 100),
        _rec("c_high_0004", 1, 1, base_t, "gemini-4-neon-high", 10_000, 250_000, 100),
    ]
    pr = ParseResult(records=recs, file_count=4)
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    assert len(report.cache_miss_alerts) == 1
    miss = report.cache_miss_alerts[0]
    assert miss.conv_id == "c_miss_0001"
    assert miss.planner_turn_index == 2
    assert miss.step_context == 35_000
    assert miss.cache_hit_rate == pytest.approx(0.2)

    bloat_by_conv = {b.conv_id: b.level for b in report.context_bloat_alerts}
    assert bloat_by_conv == {"c_high_0004": "high", "c_warn_0003": "warn"}
    sess_bloat = {s.conv_id: s.bloat_level for s in report.sessions}
    assert sess_bloat["c_ok_0002"] == "none"


def test_pricing_matching_and_alias_prefix_resolution() -> None:
    cfg: AppConfig = default_config()
    cfg.pricing["custom-pro"] = ModelPrice(10.0, 1.0, 30.0)

    # Exact match
    assert resolve_model_price("gemini-4-neon-high", cfg.pricing).output_per_1m == 12.0
    # Longest prefix match
    assert resolve_model_price("custom-pro-202611", cfg.pricing).uncached_input_per_1m == 10.0
    # Fallback to _default
    assert resolve_model_price("unknown", cfg.pricing) == cfg.pricing["_default"]
    assert resolve_model_price("brand-new-model", cfg.pricing) == cfg.pricing["_default"]

    aliases = {"a1b2": "短前缀", "a1b2c3d4": "精确长前缀"}
    assert resolve_alias("a1b2c3d4-1111-2222-3333", aliases) == "精确长前缀"
    assert resolve_alias("a1b29999-0000", aliases) == "短前缀"
    assert resolve_alias("12345678-0000", aliases) is None


def test_recent_alert_counts_filter_alerts_and_context_delta() -> None:
    now = datetime(2026, 11, 23, 12, 0, 0, tzinfo=TZ_PLUS_8)
    t_recent = (now - timedelta(hours=2)).astimezone(timezone.utc)
    t_3d = (now - timedelta(days=3)).astimezone(timezone.utc)
    t_10d = (now - timedelta(days=10)).astimezone(timezone.utc)

    recs = [
        # Recent conversation (2h ago): turn1 10K -> turn2 40K (25% hit, +30K) -> turn3 160K (90% hit, +120K) -> turn4 150K (95% hit, -10K)
        _rec("c_now", 1, 1, t_recent - timedelta(minutes=3), "gemini-4-neon-medium", 10_000, 0, 100),
        _rec("c_now", 2, 2, t_recent - timedelta(minutes=2), "gemini-4-neon-medium", 30_000, 10_000, 100),
        _rec("c_now", 3, 3, t_recent - timedelta(minutes=1), "gemini-4-neon-medium", 16_000, 144_000, 100),
        _rec("c_now", 4, 4, t_recent, "gemini-4-neon-medium", 7_500, 142_500, 100),
        # 3d old conversation: miss + high bloat
        _rec("c_3d", 1, 1, t_3d - timedelta(minutes=1), "gemini-4-neon-high", 10_000, 0, 100),
        _rec("c_3d", 2, 2, t_3d, "gemini-4-neon-high", 260_000, 0, 100),
        # 10d old conversation: miss + warn bloat
        _rec("c_10d", 1, 1, t_10d - timedelta(minutes=1), "unknown", 10_000, 0, 100),
        _rec("c_10d", 2, 2, t_10d, "unknown", 160_000, 0, 100),
    ]
    pr = ParseResult(records=recs, file_count=3)
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    assert report.recent_5h_cache_miss_count == 1
    assert report.recent_24h_bloat_count == 1

    miss_5h, bloat_5h = filter_alerts_by_window(report, "5h")
    assert [m.conv_id for m in miss_5h] == ["c_now"]
    assert [b.conv_id for b in bloat_5h] == ["c_now"]

    miss_24h, bloat_24h = filter_alerts_by_window(report, "24h")
    assert [m.conv_id for m in miss_24h] == ["c_now"]
    assert [b.conv_id for b in bloat_24h] == ["c_now"]

    miss_7d, bloat_7d = filter_alerts_by_window(report, "7d")
    assert {m.conv_id for m in miss_7d} == {"c_now", "c_3d"}
    assert {b.conv_id for b in bloat_7d} == {"c_now", "c_3d"}

    miss_all, bloat_all = filter_alerts_by_window(report, "all")
    assert len(miss_all) == 3
    assert len(bloat_all) == 3

    sess_now = {s.conv_id: s for s in report.sessions}["c_now"]
    deltas = [st["context_delta"] for st in sess_now.recent_steps]
    assert deltas == [None, 30_000, 120_000, -10_000]


def test_pace_5h_history_budget_and_insufficient_modes(tmp_path: Path) -> None:
    import json

    now = datetime(2026, 11, 23, 12, 0, 0, tzinfo=TZ_PLUS_8)

    # 1) Insufficient mode (<3 active 5h blocks in last 7d)
    insuff_recs = [
        _rec("c1", 1, 1, (now - timedelta(hours=1)).astimezone(timezone.utc), "gemini-4-neon-medium", 20_000, 0, 0),
        _rec("c1", 2, 2, (now - timedelta(days=2)).astimezone(timezone.utc), "gemini-4-neon-medium", 40_000, 0, 0),
    ]
    insuff_report = build_usage_report(
        ParseResult(records=insuff_recs, file_count=1),
        default_config(),
        Path("/tmp/brain"),
        now=now,
    )
    assert insuff_report.pace_5h.mode == "insufficient"
    assert insuff_report.pace_5h.level == "insufficient"
    assert insuff_report.pace_5h.label == "样本积累中"
    assert insuff_report.pace_5h.bar_ratio == 0.0

    # 2) History mode: 4 spaced historical 5h blocks (100K, 100K, 100K, 200K -> median=100K, peak=200K)
    base_history = [
        _rec("c_hist", 1, 1, (now - timedelta(hours=92)).astimezone(timezone.utc), "gemini-4-neon-medium", 100_000, 0, 0),
        _rec("c_hist", 2, 2, (now - timedelta(hours=68)).astimezone(timezone.utc), "gemini-4-neon-medium", 100_000, 0, 0),
        _rec("c_hist", 3, 3, (now - timedelta(hours=44)).astimezone(timezone.utc), "gemini-4-neon-medium", 100_000, 0, 0),
        _rec("c_hist", 4, 4, (now - timedelta(hours=20)).astimezone(timezone.utc), "gemini-4-neon-medium", 200_000, 0, 0),
    ]

    # 0 tokens in last 5h -> low
    rep_zero = build_usage_report(ParseResult(records=list(base_history), file_count=1), default_config(), Path("/tmp/brain"), now=now)
    assert rep_zero.pace_5h.mode == "history"
    assert rep_zero.pace_5h.level == "low"
    assert rep_zero.pace_5h.label == "轻松"
    assert rep_zero.pace_5h.history_median_tokens == 100_000
    assert rep_zero.pace_5h.history_peak_tokens == 200_000

    # Place current activity inside last 30m (only 1 current sliding window) so median/peak remain deterministic
    for cur_tokens, exp_level, exp_label in (
        (50_000, "low", "轻松"),
        (100_000, "normal", "常规节奏"),
        (150_000, "high", "高强度"),
        (185_000, "peak", "接近峰值"),
        (300_000, "peak", "刷新近7天峰值"),
    ):
        recs = list(base_history) + [
            _rec("c_cur", 1, 1, (now - timedelta(minutes=10)).astimezone(timezone.utc), "gemini-4-neon-medium", cur_tokens, 0, 0)
        ]
        rep = build_usage_report(ParseResult(records=recs, file_count=2), default_config(), Path("/tmp/brain"), now=now)
        assert rep.pace_5h.mode == "history"
        assert rep.pace_5h.level == exp_level
        assert rep.pace_5h.label == exp_label
        assert 0.0 <= rep.pace_5h.bar_ratio <= 1.0

    # 3) Custom personal_5h_budget_tokens loaded from config.json -> budget mode
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"thresholds": {"personal_5h_budget_tokens": 200_000}}), encoding="utf-8")
    loaded_cfg = load_config(cfg_path)
    assert loaded_cfg.thresholds.personal_5h_budget_tokens == 200_000

    for cur_tokens, exp_level, exp_label, exp_bar in (
        (50_000, "low", "轻松", 0.25),
        (100_000, "normal", "常规节奏", 0.50),
        (170_000, "high", "接近预算", 0.85),
        (220_000, "peak", "超出预算", 1.0),
    ):
        recs = [_rec("c_b", 1, 1, (now - timedelta(minutes=10)).astimezone(timezone.utc), "gemini-4-neon-medium", cur_tokens, 0, 0)]
        rep_b = build_usage_report(ParseResult(records=recs, file_count=1), loaded_cfg, Path("/tmp/brain"), now=now)
        assert rep_b.pace_5h.mode == "budget"
        assert rep_b.pace_5h.level == exp_level
        assert rep_b.pace_5h.label == exp_label
        assert rep_b.pace_5h.bar_ratio == pytest.approx(exp_bar)


def test_compacted_pending_and_recovery_after_next_turn() -> None:
    now = datetime(2026, 11, 23, 12, 0, 0, tzinfo=TZ_PLUS_8)
    t_resp = datetime(2026, 11, 23, 2, 0, 0, tzinfo=timezone.utc)
    t_cp = datetime(2026, 11, 23, 2, 5, 0, tzinfo=timezone.utc)
    t_after = datetime(2026, 11, 23, 2, 6, 0, tzinfo=timezone.utc)

    r_high = _rec("c_cmp", 144, 1, t_resp, "gemini-4-neon-medium", 3_500, 257_000, 300)
    pr_compacted = ParseResult(
        records=[r_high],
        file_count=1,
        latest_checkpoints={"c_cmp": CheckpointInfo(step_index=146, created_at=t_cp)},
    )
    rep_cmp = build_usage_report(pr_compacted, default_config(), Path("/tmp/brain"), now=now)
    sess_cmp = rep_cmp.sessions[0]
    assert sess_cmp.is_compacted_pending is True
    assert sess_cmp.bloat_level == "compacted"
    assert sess_cmp.last_checkpoint_local is not None
    assert rep_cmp.context_bloat_alerts == []
    assert rep_cmp.recent_24h_bloat_count == 0

    r_next = _rec("c_cmp", 148, 2, t_after, "gemini-4-neon-medium", 10_000, 5_000, 200)
    pr_recovered = ParseResult(
        records=[r_high, r_next],
        file_count=1,
        latest_checkpoints={"c_cmp": CheckpointInfo(step_index=146, created_at=t_cp)},
    )
    rep_rec = build_usage_report(pr_recovered, default_config(), Path("/tmp/brain"), now=now)
    sess_rec = rep_rec.sessions[0]
    assert sess_rec.is_compacted_pending is False
    assert sess_rec.bloat_level == "none"
    assert sess_rec.latest_context == 15_000


def test_model_context_window_resolution_and_config_override(tmp_path: Path) -> None:
    cfg = default_config()
    assert resolve_model_context_window("gemini-4-neon-medium", cfg.model_context_windows) == 512_000
    assert resolve_model_context_window("gemini-4-neon-high", cfg.model_context_windows) == 512_000
    assert resolve_model_context_window("gemini-4-hydrogen-xhigh", cfg.model_context_windows) == 1_000_000
    assert resolve_model_context_window("unknown", cfg.model_context_windows) is None

    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        '{"model_context_windows": {"gemini-4-neon-medium": 1000000, "custom-model": 128000}}',
        encoding="utf-8",
    )
    loaded = load_config(cfg_path)
    assert resolve_model_context_window("gemini-4-neon-medium", loaded.model_context_windows) == 1_000_000
    assert resolve_model_context_window("gemini-4-neon-high", loaded.model_context_windows) == 512_000
    assert resolve_model_context_window("custom-model-v1", loaded.model_context_windows) == 128_000


def test_archived_hiding_plan_a_keeps_historical_totals() -> None:
    now = datetime(2026, 11, 23, 14, 0, 0, tzinfo=TZ_PLUS_8)
    t_active = datetime(2026, 11, 23, 5, 0, 0, tzinfo=timezone.utc)
    t_archived = datetime(2026, 11, 23, 5, 30, 0, tzinfo=timezone.utc)

    r_act = _rec("c_act", 1, 1, t_active, "gemini-4-neon-high", 20_000, 30_000, 500)
    r_arch = _rec("c_arch", 1, 1, t_archived, "gemini-4-hydrogen-xhigh", 260_000, 0, 1_000)

    pr = ParseResult(
        records=[r_act, r_arch],
        file_count=2,
        conversation_mtimes={"c_act": 100.0, "c_arch": 200.0},
        archived_conv_ids={"c_arch"},
    )
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    assert report.active_session is not None
    assert report.active_session.conv_id == "c_act"
    assert report.active_session.is_archived is False

    # Bloat alerts & 24h bloat counter hide archived conversations
    assert report.context_bloat_alerts == []
    assert report.recent_24h_bloat_count == 0

    # Historical totals, 7d, 5h, and model breakdowns retain archived conversations completely
    assert report.total_conversations == 2
    assert report.summary.steps == 2
    assert report.summary.total == r_act.step_total + r_arch.step_total
    assert report.last_7d.total == report.summary.total
    assert report.rolling_5h.total == report.summary.total
    assert {m.model for m in report.models} == {"gemini-4-neon-high", "gemini-4-hydrogen-xhigh"}

    by_id = {s.conv_id: s for s in report.sessions}
    assert by_id["c_arch"].is_archived is True
    assert by_id["c_act"].is_archived is False

    # Edge case: all conversations archived -> active_session is None, totals preserved
    pr_all_arch = ParseResult(
        records=[r_act, r_arch],
        file_count=2,
        archived_conv_ids={"c_act", "c_arch"},
    )
    rep_none = build_usage_report(pr_all_arch, default_config(), Path("/tmp/brain"), now=now)
    assert rep_none.active_session is None
    assert rep_none.summary.total == report.summary.total


def test_latest_model_and_context_window_follow_most_recent_known() -> None:
    now = datetime(2026, 11, 23, 14, 0, 0, tzinfo=TZ_PLUS_8)
    base_t = datetime(2026, 11, 23, 5, 0, 0, tzinfo=timezone.utc)

    # 3 historical turns on hydrogen-xhigh (1M) + latest turn switched to neon-high (512K)
    recs = [
        _rec("c_mix", 1, 1, base_t, "gemini-4-hydrogen-xhigh", 10_000, 0, 100),
        _rec("c_mix", 2, 2, base_t + timedelta(minutes=1), "gemini-4-hydrogen-xhigh", 5_000, 20_000, 100),
        _rec("c_mix", 3, 3, base_t + timedelta(minutes=2), "gemini-4-hydrogen-xhigh", 5_000, 30_000, 100),
        _rec("c_mix", 4, 4, base_t + timedelta(minutes=3), "gemini-4-neon-high", 5_000, 155_000, 200),
    ]
    report = build_usage_report(ParseResult(records=recs, file_count=1), default_config(), Path("/tmp/brain"), now=now)
    sess = report.sessions[0]
    assert sess.primary_model == "gemini-4-hydrogen-xhigh"
    assert sess.latest_model == "gemini-4-neon-high"
    assert sess.model_context_window == 512_000
    assert report.context_bloat_alerts[0].latest_model == "gemini-4-neon-high"

    # Trailing unknown model preserves previous known model as latest_model
    recs_with_unknown = recs + [
        _rec("c_mix", 5, 5, base_t + timedelta(minutes=4), "unknown", 5_000, 160_000, 100),
    ]
    report_u = build_usage_report(
        ParseResult(records=recs_with_unknown, file_count=1),
        default_config(),
        Path("/tmp/brain"),
        now=now,
    )
    sess_u = report_u.sessions[0]
    assert sess_u.latest_model == "gemini-4-neon-high"
    assert sess_u.model_context_window == 512_000



def test_context_trace_and_hourly_7d_buckets() -> None:
    now = datetime(2026, 11, 22, 18, 0, 0, tzinfo=TZ_PLUS_8)
    recs = []
    for turn in range(1, 26):
        created = datetime(2026, 11, 22, 1, 0, 0, tzinfo=timezone.utc) + timedelta(minutes=turn)
        ctx = 60_000 + turn * 1_000
        uncached, cache_read = (ctx, 0) if turn == 23 else (2_000, ctx - 2_000)
        recs.append(_rec("convtrace0001", turn * 2, turn, created, "gemini-4-neon-medium", uncached, cache_read, 100))
    # One step 3 days earlier at 21:30 local (13:30 UTC) and one outside the 7-day window.
    recs.append(_rec("convtrace0002", 1, 1, datetime(2026, 11, 19, 13, 30, 0, tzinfo=timezone.utc), "gemini-4-neon-medium", 1_000, 0, 0))
    recs.append(_rec("convtrace0002", 2, 2, datetime(2026, 11, 1, 13, 30, 0, tzinfo=timezone.utc), "gemini-4-neon-medium", 9_999, 0, 0))

    pr = ParseResult(records=recs, file_count=2)
    report = build_usage_report(pr, default_config(), Path("/tmp/brain"), now=now)

    sess = next(s for s in report.sessions if s.conv_id == "convtrace0001")
    assert len(sess.context_trace) == 20
    assert [p[0] for p in sess.context_trace] == list(range(6, 26))
    assert sess.context_trace[-1][1] == sess.latest_context
    assert [p[0] for p in sess.context_trace if p[2] == 1] == [23]

    assert len(report.hourly_7d) == 7 and all(len(row) == 24 for row in report.hourly_7d)
    # Today (last row) 09:01–09:25 local holds all 25 turns of convtrace0001.
    assert report.hourly_7d[6][9] == sum(r.step_total for r in recs if r.conv_id == "convtrace0001")
    assert report.hourly_7d[3][21] == 1_000
    assert sum(map(sum, report.hourly_7d)) == report.last_7d.total
