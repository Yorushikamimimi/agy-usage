"""End-to-end CLI tests covering the 3+1 slimmed commands, JSON output, --no-cost, alias, and write guard."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agy_usage.cli import main
from agy_usage.config import default_config, save_config
from agy_usage.render import fmt_compact


def _seed_logs(data_dir: Path) -> None:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conv1 = data_dir / "a1b2c3d4-1111-2222-3333-444455556666" / ".system_generated" / "logs" / "transcript.jsonl"
    conv1.parent.mkdir(parents=True, exist_ok=True)
    conv1.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": now_iso,
                        "model": "gemini-4-neon-high",
                        "input_tokens": 20_000,
                        "cache_read_tokens": 0,
                        "output_tokens": 1_000,
                    }
                ),
                json.dumps(
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": now_iso,
                        "model": "gemini-4-neon-high",
                        "input_tokens": 35_000,
                        "cache_read_tokens": 5_000,
                        "output_tokens": 800,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )


def test_cli_3plus1_commands_and_json_and_no_cost(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    _seed_logs(data_dir)

    # Default view shows active session with current-conv cumulative line, pure K/M/B units, 5h pace, and inline recent cache miss highlight
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    default_out = capsys.readouterr().out
    assert "当前活跃对话" in default_out
    assert "本对话累计" in default_out
    assert "40.0K" in default_out
    assert "K(千)" not in default_out
    assert "512K" in default_out
    assert "近 5h 节奏" in default_out
    assert "近期健康提醒" in default_out
    assert "缓存失效" in default_out
    assert "agy-usage stats" in default_out

    for argv in (
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats", "--all", "--top", "5", "--sort", "total"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "watch", "--once"],
    ):
        rc = main(argv)
        assert rc == 0
        out = capsys.readouterr().out
        assert "a1b2c3d4" in out

    # Test --json both before and after subcommands
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    summary_data = json.loads(capsys.readouterr().out)
    assert "summary" in summary_data and "active_session" in summary_data
    assert "pace_5h" in summary_data
    assert summary_data["context_warn_threshold"] == 150_000
    assert summary_data["summary"]["steps"] == 2

    assert main(["--json", "--data-dir", str(data_dir), "--config", str(cfg_path), "stats"]) == 0
    stats_before = json.loads(capsys.readouterr().out)
    assert stats_before["models"][0]["model"] == "gemini-4-neon-high"
    assert len(stats_before["sessions"]) == 1
    assert len(stats_before["trends_5h"]) == 10
    assert len(stats_before["trends_7d"]) == 7
    assert stats_before["alert_window"] == "24h"
    assert len(stats_before["cache_miss_alerts"]) == 1

    assert main(["stats", "--all", "--top", "15", "--sort", "total", "--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    stats_after = json.loads(capsys.readouterr().out)
    assert stats_after["sort"] == "total"
    assert stats_after["top"] == 15
    assert stats_after["alert_window"] == "all"
    assert "estimated_cost_usd" in stats_after["cache_miss_alerts"][0]

    # watch --json is explicitly unsupported with exit code 2
    assert main(["watch", "--once", "--json", "--data-dir", str(data_dir), "--config", str(cfg_path)]) == 2
    capsys.readouterr()

    # Test --no-cost removes cost labels and USD values from rendered text & JSON
    for sub_args in (
        ["--no-cost"],
        ["--detail", "--no-cost"],
        ["stats", "--no-cost"],
        ["stats", "--all", "--no-cost"],
        ["watch", "--once", "--no-cost"],
    ):
        rc = main(["--data-dir", str(data_dir), "--config", str(cfg_path), *sub_args])
        assert rc == 0
        out = capsys.readouterr().out
        assert "Est. API Equiv." not in out
        assert "参考费用" not in out
        assert "USD" not in out
        assert "$" not in out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--no-cost", "--json"]) == 0
    no_cost_summary = json.loads(capsys.readouterr().out)
    assert "estimated_cost_usd" not in no_cost_summary["summary"]
    assert "pace_5h" in no_cost_summary
    assert "estimated_cost_usd" not in no_cost_summary["pace_5h"]

    assert main(["stats", "--data-dir", str(data_dir), "--config", str(cfg_path), "--no-cost", "--json"]) == 0
    no_cost_stats = json.loads(capsys.readouterr().out)
    assert "estimated_cost_usd" not in no_cost_stats["models"][0]
    assert "estimated_cost_usd" not in no_cost_stats["cache_miss_alerts"][0]


def test_alias_command_and_read_only_data_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    _seed_logs(data_dir)
    before_files = sorted(str(p.relative_to(data_dir)) for p in data_dir.rglob("*"))

    # Empty alias list shows config path without creating config.json
    assert main(["--config", str(cfg_path), "alias"]) == 0
    empty_out = capsys.readouterr().out
    assert str(cfg_path) in empty_out
    assert not cfg_path.exists()

    # Bind alias using simplified positional syntax
    assert main(["--config", str(cfg_path), "alias", "a1b2c3d4", "核心项目"]) == 0
    assert cfg_path.is_file()
    capsys.readouterr()

    # List aliases in JSON and terminal
    assert main(["--config", str(cfg_path), "alias", "--json"]) == 0
    list_payload = json.loads(capsys.readouterr().out)
    assert list_payload["aliases"] == {"a1b2c3d4": "核心项目"}

    assert main(["--config", str(cfg_path), "alias"]) == 0
    list_out = capsys.readouterr().out
    assert "核心项目" in list_out
    assert str(cfg_path) in list_out

    # Alias appears in stats output
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"]) == 0
    assert "核心项目" in capsys.readouterr().out

    # Remove alias with --rm
    assert main(["--config", str(cfg_path), "alias", "--rm", "a1b2c3d4"]) == 0
    capsys.readouterr()

    assert main(["--config", str(cfg_path), "alias", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["aliases"] == {}

    # Invalid alias argument combinations return exit code 2
    assert main(["--config", str(cfg_path), "alias", "a1b2c3d4"]) == 2
    assert main(["--config", str(cfg_path), "alias", "--rm", "a1b2c3d4", "extra"]) == 2
    capsys.readouterr()

    after_files = sorted(str(p.relative_to(data_dir)) for p in data_dir.rglob("*"))
    assert before_files == after_files


def test_legacy_removed_subcommands_rejected() -> None:
    for legacy in ("models", "sessions", "trends", "alerts", "summary", "config"):
        with pytest.raises(SystemExit) as exc_info:
            main([legacy])
        assert exc_info.value.code == 2


def test_save_config_refuses_antigravity_directory() -> None:
    forbidden = Path.home() / ".gemini" / "antigravity" / "evil-config.json"
    with pytest.raises(ValueError, match="Refusing to write inside read-only Antigravity directory"):
        save_config(default_config(), forbidden)


def test_summary_detail_stats_window_and_unknown_label(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    now_utc = datetime.now(timezone.utc)
    recent_iso = (now_utc - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_iso = (now_utc - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Older huge conversation with null model (should map to "早期未记录" in UI, "unknown" in JSON)
    old_t = data_dir / "11111111-0000-0000-0000-000000000000" / ".system_generated" / "logs" / "transcript.jsonl"
    old_t.parent.mkdir(parents=True, exist_ok=True)
    old_t.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": old_iso,
                        "model": None,
                        "input_tokens": 500_000,
                        "cache_read_tokens": 0,
                        "output_tokens": 1_000,
                    }
                ),
                json.dumps(
                    {
                        "step_index": 2,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": old_iso,
                        "model": None,
                        "input_tokens": 260_000,
                        "cache_read_tokens": 0,
                        "output_tokens": 500,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    # Recent smaller conversation
    rec_t = data_dir / "22222222-0000-0000-0000-000000000000" / ".system_generated" / "logs" / "transcript.jsonl"
    rec_t.parent.mkdir(parents=True, exist_ok=True)
    rec_t.write_text(
        json.dumps(
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": recent_iso,
                "model": "gemini-4-hydrogen-xhigh",
                "input_tokens": 12_000,
                "cache_read_tokens": 0,
                "output_tokens": 300,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # Default summary omits per-model table; --detail shows it
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    default_out = capsys.readouterr().out
    assert "按模型分拆用量" not in default_out
    assert "历史累计" in default_out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--detail"]) == 0
    detail_out = capsys.readouterr().out
    assert "按模型分拆用量" in detail_out
    assert "早期未记录" in detail_out

    # default stats: concise 1-screen view (models + top 5 + 7d trends + 1-line alert summary, NO 5h trend table)
    assert main(["stats", "--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    stats_out = capsys.readouterr().out
    assert "早期未记录" in stats_out
    assert "近 7 天用量趋势" in stats_out
    assert "用量柱图 (相对峰值)" in stats_out
    assert "非额度上限" in stats_out
    assert "近 5 小时用量趋势" not in stats_out
    assert "--all" in stats_out

    # stats --all expands 5h trends and full alert tables
    assert main(["stats", "--all", "--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    stats_all_out = capsys.readouterr().out
    assert "近 5 小时用量趋势" in stats_all_out
    assert "上下文膨胀提醒" in stats_all_out
    assert "缓存失效告警" in stats_all_out

    assert main(["stats", "--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    stats_json = json.loads(capsys.readouterr().out)
    assert any(m["model"] == "unknown" for m in stats_json["models"])
    assert stats_json["sort"] == "recent"
    assert stats_json["top"] == 5
    assert stats_json["sessions"][0]["short_id"] == "22222222"
    assert stats_json["alert_window"] == "24h"
    assert stats_json["cache_miss_alerts"] == []
    assert stats_json["total_cache_miss_alerts"] == 1
    assert stats_json["total_context_bloat_alerts"] == 1

    assert main(["stats", "--all", "--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    stats_all_json = json.loads(capsys.readouterr().out)
    assert stats_all_json["top"] == 20
    assert stats_all_json["alert_window"] == "all"
    assert len(stats_all_json["cache_miss_alerts"]) == 1
    assert len(stats_all_json["context_bloat_alerts"]) == 1


def test_chinese_units_and_title_vs_alias_precedence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fmt_compact(850) == "850"
    assert fmt_compact(9_500) == "9.5K"
    assert fmt_compact(20_000) == "20.0K"
    assert fmt_compact(250_000) == "250.0K"
    assert fmt_compact(31_930_000) == "31.93M"
    assert fmt_compact(1_780_000_000) == "1.78B"
    assert fmt_compact(-25_000) == "-25.0K"

    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    _seed_logs(data_dir)
    conv_id = "a1b2c3d4-1111-2222-3333-444455556666"

    db_path = data_dir.parent / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text)")
    conn.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (conv_id, "示例项目对话"))
    conn.commit()
    conn.close()

    # Auto title from DB appears in default view, stats, and watch (including --conv title substring match)
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    assert "示例项目对话" in capsys.readouterr().out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"]) == 0
    assert "示例项目对话" in capsys.readouterr().out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "watch", "--once", "--conv", "示例"]) == 0
    assert "示例项目对话" in capsys.readouterr().out

    # Root command --conv focuses matched conversation and handles unmatched cleanly
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--conv", "示例"]) == 0
    conv_out = capsys.readouterr().out
    assert "指定对话" in conv_out
    assert "示例项目对话" in conv_out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--conv", "不存在的关键词"]) == 0
    miss_conv_out = capsys.readouterr().out
    assert "未找到匹配的对话" in miss_conv_out

    # Manual alias overrides automatic DB title
    assert main(["--config", str(cfg_path), "alias", "a1b2c3d4", "手动别名优先"]) == 0
    capsys.readouterr()

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    out_after_alias = capsys.readouterr().out
    assert "手动别名优先" in out_after_alias
    assert "示例项目对话" not in out_after_alias


def test_v16_over_threshold_no_gt100_window_and_compacted_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1) Session exceeding 250K suggested threshold (260.5K) -> must NOT print 104%
    conv_over = data_dir / "aaaa1111-0000-0000-0000-000000000000" / ".system_generated" / "logs" / "transcript.jsonl"
    conv_over.parent.mkdir(parents=True, exist_ok=True)
    conv_over.write_text(
        json.dumps(
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": now_iso,
                "model": "gemini-4-neon-medium",
                "input_tokens": 3_500,
                "cache_read_tokens": 257_000,
                "output_tokens": 200,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    over_out = capsys.readouterr().out
    assert "已超 250.0K 建议线" in over_out
    assert "104%" not in over_out
    assert "512K" in over_out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    over_json = json.loads(capsys.readouterr().out)
    assert over_json["active_session"]["model_context_window"] == 512_000
    assert over_json["active_session"]["is_compacted_pending"] is False

    # 2) Append /compact USER_INPUT + CHECKPOINT -> enters compacted pending state
    cp_iso = (datetime.now(timezone.utc) + timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conv_over.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "step_index": 11,
                    "type": "CHECKPOINT",
                    "status": "DONE",
                    "created_at": cp_iso,
                }
            )
            + "\n"
        )

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    cmp_out = capsys.readouterr().out
    assert "已压缩" in cmp_out
    assert "待下轮更新" in cmp_out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"]) == 0
    cmp_stats_out = capsys.readouterr().out
    assert "已压缩" in cmp_stats_out

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    cmp_json = json.loads(capsys.readouterr().out)
    sess = cmp_json["active_session"]
    assert sess["is_compacted_pending"] is True
    assert sess["bloat_level"] == "compacted"
    assert cmp_json["context_bloat_alerts"] == []


def test_v17_archived_hiding_and_latest_model_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    now_utc = datetime.now(timezone.utc)
    t_old_arch = (now_utc - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t_same_arch = (now_utc - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t_active_early = (now_utc - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    t_active_late = (now_utc - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

    id_same_arch = "1111aaaa-0000-0000-0000-000000000001"
    id_active = "2222bbbb-0000-0000-0000-000000000002"
    id_distinct_arch = "3333cccc-0000-0000-0000-000000000003"

    def _write(cid: str, entries: list[dict[str, object]]) -> None:
        path = data_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    # Archived same-title conversation with newer timestamp & huge context
    _write(
        id_same_arch,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": t_same_arch,
                "model": "gemini-4-hydrogen-xhigh",
                "input_tokens": 260_000,
                "cache_read_tokens": 0,
                "output_tokens": 500,
            }
        ],
    )
    # Distinct archived older conversation
    _write(
        id_distinct_arch,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": t_old_arch,
                "model": "gemini-4-neon-low",
                "input_tokens": 100_000,
                "cache_read_tokens": 0,
                "output_tokens": 400,
            }
        ],
    )
    # Active unarchived conversation: 2 turns hydrogen-xhigh, latest turn switched to neon-high
    _write(
        id_active,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": t_active_early,
                "model": "gemini-4-hydrogen-xhigh",
                "input_tokens": 10_000,
                "cache_read_tokens": 0,
                "output_tokens": 100,
            },
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": t_active_early,
                "model": "gemini-4-hydrogen-xhigh",
                "input_tokens": 5_000,
                "cache_read_tokens": 15_000,
                "output_tokens": 100,
            },
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": t_active_late,
                "model": "gemini-4-neon-high",
                "input_tokens": 5_000,
                "cache_read_tokens": 45_000,
                "output_tokens": 200,
            },
        ],
    )

    db_path = data_dir.parent / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text)")
    conn.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (id_same_arch, "同名项目"))
    conn.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (id_active, "同名项目"))
    conn.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (id_distinct_arch, "归档旧会话"))
    conn.execute(
        "CREATE TABLE conversations_fts (conversation_id text, chunk_index integer, archived integer)"
    )
    conn.execute("INSERT INTO conversations_fts VALUES (?, -1, 1)", (id_same_arch,))
    conn.execute("INSERT INTO conversations_fts VALUES (?, -1, 0)", (id_active,))
    conn.execute("INSERT INTO conversations_fts VALUES (?, -1, 1)", (id_distinct_arch,))
    conn.commit()
    conn.close()

    # Default summary focuses active unarchived session with latest_model + 512K + (+1模型)
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    default_out = capsys.readouterr().out
    assert "2222bbbb" in default_out
    assert "gemini-4-neon-high (+1模型)" in default_out
    assert "512K" in default_out
    assert "1111aaaa" not in default_out
    assert "归档旧会话" not in default_out

    # --conv matching same title prefers unarchived session
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--conv", "同名项目"]) == 0
    conv_out = capsys.readouterr().out
    assert "2222bbbb" in conv_out
    assert "1111aaaa" not in conv_out

    # Explicit archived prefix still lets user inspect that archived session
    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path), "--conv", "3333cccc"]) == 0
    arch_conv_out = capsys.readouterr().out
    assert "3333cccc" in arch_conv_out
    assert "已归档" in arch_conv_out

    # Default stats & stats --json hide archived sessions while keeping historical totals
    assert main(["stats", "--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    stats_out = capsys.readouterr().out
    assert "归档旧会话" not in stats_out
    assert "gemini-4-neon-high (+1)" in stats_out

    assert main(["stats", "--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]) == 0
    stats_json = json.loads(capsys.readouterr().out)
    assert stats_json["total_conversations"] == 3
    assert [s["conv_id"] for s in stats_json["sessions"]] == [id_active]

    # stats --all shows archived sessions with (已归档) label
    assert main(["stats", "--all", "--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    stats_all_out = capsys.readouterr().out
    assert "归档旧会话" in stats_all_out
    assert "(已归档)" in stats_all_out


def test_root_json_compact_drops_step_traces_and_old_alerts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import datetime, timedelta, timezone

    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    now = datetime.now(timezone.utc)

    def row(ts: datetime, step: int) -> str:
        return json.dumps(
            {
                "step_index": step,
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "model": "gemini-4-neon-medium",
                "input_tokens": 40_000,
                "cache_read_tokens": 0,
                "output_tokens": 100,
            }
        )

    t_path = data_dir / "abab0000-0000-0000-0000-000000000006" / ".system_generated" / "logs" / "transcript.jsonl"
    t_path.parent.mkdir(parents=True)
    old = now - timedelta(days=2)
    t_path.write_text(
        "\n".join([row(old, 1), row(old + timedelta(minutes=1), 2), row(now - timedelta(minutes=5), 3)]) + "\n",
        encoding="utf-8",
    )

    base = ["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"]
    assert main(base) == 0
    full = json.loads(capsys.readouterr().out)
    assert len(full["cache_miss_alerts"]) == 2
    assert full["sessions"][0]["recent_steps"]

    assert main(base + ["--compact"]) == 0
    compact = json.loads(capsys.readouterr().out)
    assert len(compact["cache_miss_alerts"]) == 1
    assert compact["cache_miss_alerts"][0]["step_index"] == 3
    assert "recent_steps" not in compact["sessions"][0]
    assert compact["summary"] == full["summary"]
    assert [pt[0] for pt in compact["sessions"][0]["context_trace"]] == [1, 2, 3]
    assert len(compact["hourly_7d"]) == 7
