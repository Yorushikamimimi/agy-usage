"""Tests for strict metadata-only privacy boundary and parser fault tolerance."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from agy_usage.cli import main
from agy_usage.config import default_config
from agy_usage.parser import (
    load_all_transcripts,
    load_conversation_metadata,
    load_conversation_titles,
    parse_transcript_file,
)
from agy_usage.stats import build_usage_report

CANARY_CONTENT = "CANARY_SECRET_CONTENT_9F3A"
CANARY_THINKING = "CANARY_SECRET_THINKING_7B2E"
CANARY_TOOL = "CANARY_SECRET_TOOL_CALL_4D1C"
CANARY_MEDIA = "CANARY_SECRET_MEDIA_8E5B"
CANARY_EXTRA = "CANARY_SECRET_EXTRA_2A9D"


def _write_transcript(root: Path, conv_id: str, lines: list[str]) -> Path:
    t_path = root / conv_id / ".system_generated" / "logs" / "transcript.jsonl"
    t_path.parent.mkdir(parents=True, exist_ok=True)
    t_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return t_path


def test_canary_body_never_leaks_anywhere(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    conv_id = "abcdef12-3456-7890-abcd-ef1234567890"

    row1 = {
        "step_index": 0,
        "source": "USER_EXPLICIT",
        "type": "USER_INPUT",
        "status": "DONE",
        "created_at": "2026-11-22T10:00:00Z",
        "content": CANARY_CONTENT,
    }
    row2 = {
        "step_index": 1,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": "2026-11-22T10:01:00Z",
        "model": "gemini-4-neon-medium",
        "input_tokens": 12000,
        "cache_read_tokens": 0,
        "output_tokens": 500,
        "content": CANARY_CONTENT,
        "thinking": CANARY_THINKING,
        "tool_calls": [{"name": CANARY_TOOL, "args": {"secret": CANARY_TOOL}}],
        "media": [{"uri": CANARY_MEDIA}],
        "custom_secret": CANARY_EXTRA,
    }
    row3 = {
        "step_index": 2,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "created_at": "2026-11-22T10:02:00Z",
        "model": "gemini-4-neon-medium",
        "input_tokens": 35000,
        "cache_read_tokens": 5000,
        "output_tokens": 600,
        "content": CANARY_CONTENT,
        "thinking": CANARY_THINKING,
    }
    _write_transcript(
        data_dir,
        conv_id,
        [json.dumps(row1), json.dumps(row2), json.dumps(row3)],
    )

    canaries = [CANARY_CONTENT, CANARY_THINKING, CANARY_TOOL, CANARY_MEDIA, CANARY_EXTRA]

    parsed = load_all_transcripts(data_dir)
    assert len(parsed.records) == 2
    parsed_repr = repr(parsed)
    for canary in canaries:
        assert canary not in parsed_repr

    report = build_usage_report(parsed, default_config(), data_dir)
    report_json = json.dumps(report.to_dict(), ensure_ascii=False)
    for canary in canaries:
        assert canary not in report_json

    for argv in (
        ["--data-dir", str(data_dir), "--config", str(cfg_path)],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "--detail"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats", "--all"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats", "--json"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "watch", "--once"],
    ):
        rc = main(argv)
        assert rc == 0
        out = capsys.readouterr()
        combined = out.out + out.err
        for canary in canaries:
            assert canary not in combined


def test_truncated_trailing_line_skipped_gracefully(tmp_path: Path) -> None:
    t_path = tmp_path / "conv-1" / ".system_generated" / "logs" / "transcript.jsonl"
    t_path.parent.mkdir(parents=True, exist_ok=True)
    valid_line = json.dumps(
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-11-22T12:00:00Z",
            "model": "gemini-4-neon-high",
            "input_tokens": 1000,
            "cache_read_tokens": 2000,
            "output_tokens": 300,
        }
    )
    partial_line = '{"step_index": 2, "type": "PLANNER_RESPONSE", "input_tokens": 500'
    t_path.write_text(valid_line + "\n" + partial_line, encoding="utf-8")

    records, skipped = parse_transcript_file(t_path, "conv-1")
    assert len(records) == 1
    assert skipped == 1
    assert records[0].step_context == 3000
    assert records[0].output == 300


def test_skips_non_planner_and_running_without_tokens_and_handles_missing_fields(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "brain"
    rows = [
        {
            "step_index": 0,
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-11-22T08:00:00Z",
            "input_tokens": 999,
        },
        {
            "step_index": 1,
            "type": "GENERIC",
            "status": "RUNNING",
            "created_at": "2026-11-22T08:00:01Z",
        },
        {
            "step_index": 2,
            "type": "SYSTEM_MESSAGE",
            "status": "DONE",
            "created_at": "2026-11-22T08:00:02Z",
        },
        {
            "step_index": 3,
            "type": "PLANNER_RESPONSE",
            "status": "RUNNING",
            "created_at": "2026-11-22T08:00:03Z",
        },
        {
            "step_index": 4,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-11-22T08:00:05Z",
            "model": None,
            "input_tokens": -50,
            "cache_read_tokens": True,
            "output_tokens": 120.9,
        },
        {
            "step_index": 5,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-11-22T08:00:10Z",
            "model": "   ",
            "input_tokens": 400,
            "cache_read_tokens": 600,
            "output_tokens": None,
        },
    ]
    _write_transcript(data_dir, "conv-edge", [json.dumps(r) for r in rows])

    result = load_all_transcripts(data_dir)
    assert result.file_count == 1
    assert len(result.records) == 2

    first, second = result.records
    assert first.model == "unknown"
    assert first.planner_turn_index == 1
    assert first.uncached_input == 0
    assert first.cache_read == 0  # bool True must not be counted as 1
    assert first.output == 120

    assert second.model == "unknown"
    assert second.planner_turn_index == 2
    assert second.uncached_input == 400
    assert second.cache_read == 600
    assert second.output == 0


def test_missing_or_empty_data_dir_graceful(tmp_path: Path) -> None:
    missing = load_all_transcripts(tmp_path / "does_not_exist")
    assert missing.file_count == 0
    assert missing.records == []
    assert missing.skipped_lines == 0

    empty_dir = tmp_path / "empty_brain"
    empty_dir.mkdir()
    empty = load_all_transcripts(empty_dir)
    assert empty.file_count == 0
    assert empty.records == []
    assert empty.titles == {}


def test_conversation_summaries_db_reads_only_title_never_preview(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    conv_id = "deadbeef-1111-2222-3333-444455556666"
    _write_transcript(
        data_dir,
        conv_id,
        [
            json.dumps(
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "status": "DONE",
                    "created_at": "2026-11-22T12:00:00Z",
                    "model": "gemini-4-neon-medium",
                    "input_tokens": 12_000,
                    "cache_read_tokens": 0,
                    "output_tokens": 400,
                }
            )
        ],
    )

    db_canary = "CANARY_DB_PREVIEW_SECRET"
    db_path = data_dir.parent / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text, preview text)"
    )
    conn.execute(
        "INSERT INTO conversation_summaries (conversation_id, title, preview) VALUES (?, ?, ?)",
        (conv_id, "测试对话标题", db_canary),
    )
    conn.commit()
    conn.close()

    parsed = load_all_transcripts(data_dir)
    assert parsed.titles == {conv_id: "测试对话标题"}
    assert db_canary not in repr(parsed)

    report = build_usage_report(parsed, default_config(), data_dir)
    report_json = json.dumps(report.to_dict(), ensure_ascii=False)
    assert "测试对话标题" in report_json
    assert db_canary not in report_json

    for argv in (
        ["--data-dir", str(data_dir), "--config", str(cfg_path)],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "watch", "--once"],
    ):
        assert main(argv) == 0
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert "测试对话标题" in captured.out
        assert db_canary not in combined

    # Corrupt database fails silently without raising
    corrupt_root = tmp_path / "corrupt_root"
    corrupt_brain = corrupt_root / "brain"
    corrupt_brain.mkdir(parents=True)
    (corrupt_root / "conversation_summaries.db").write_bytes(b"NOT_A_VALID_SQLITE_DB")
    assert load_conversation_titles(corrupt_brain) == {}
    assert load_conversation_metadata(corrupt_brain) == ({}, set())


def test_conversations_fts_reads_archived_flag_never_body(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    active_id = "11112222-aaaa-bbbb-cccc-000000000001"
    archived_id = "33334444-aaaa-bbbb-cccc-000000000002"

    for cid in (active_id, archived_id):
        _write_transcript(
            data_dir,
            cid,
            [
                json.dumps(
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "created_at": "2026-11-23T08:00:00Z",
                        "model": "gemini-4-neon-medium",
                        "input_tokens": 12_000,
                        "cache_read_tokens": 0,
                        "output_tokens": 300,
                    }
                )
            ],
        )

    canary_user_body = "CANARY_FTS_USER_BODY_SECRET"
    canary_agent_body = "CANARY_FTS_AGENT_BODY_SECRET"
    canary_preview = "CANARY_DB_PREVIEW_SECRET"

    db_path = data_dir.parent / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text, preview text)"
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
        (active_id, "活跃标题", canary_preview),
    )
    conn.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?, ?)",
        (archived_id, "已归档标题", canary_preview),
    )
    conn.execute(
        """
        CREATE TABLE conversations_fts (
            conversation_id text,
            chunk_index integer,
            archived integer,
            title text,
            user_body text,
            agent_body text
        )
        """
    )
    conn.execute(
        "INSERT INTO conversations_fts VALUES (?, -1, 0, ?, '', '')",
        (active_id, "活跃标题"),
    )
    conn.execute(
        "INSERT INTO conversations_fts VALUES (?, 0, 0, ?, ?, ?)",
        (active_id, "活跃标题", canary_user_body, canary_agent_body),
    )
    conn.execute(
        "INSERT INTO conversations_fts VALUES (?, -1, 1, ?, '', '')",
        (archived_id, "已归档标题"),
    )
    conn.execute(
        "INSERT INTO conversations_fts VALUES (?, 0, 0, ?, ?, ?)",
        (archived_id, "已归档标题", canary_user_body, canary_agent_body),
    )
    conn.commit()
    conn.close()

    parsed = load_all_transcripts(data_dir)
    assert parsed.titles == {active_id: "活跃标题", archived_id: "已归档标题"}
    assert parsed.archived_conv_ids == {archived_id}

    canaries = [canary_user_body, canary_agent_body, canary_preview]
    parsed_repr = repr(parsed)
    for canary in canaries:
        assert canary not in parsed_repr

    report = build_usage_report(parsed, default_config(), data_dir)
    report_json = json.dumps(report.to_dict(), ensure_ascii=False)
    for canary in canaries:
        assert canary not in report_json

    for argv in (
        ["--data-dir", str(data_dir), "--config", str(cfg_path)],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "--json"],
        ["--data-dir", str(data_dir), "--config", str(cfg_path), "stats", "--all"],
    ):
        assert main(argv) == 0
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        for canary in canaries:
            assert canary not in combined


def test_checkpoint_detection_and_privacy_boundary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "brain"
    cfg_path = tmp_path / "cfg" / "config.json"
    conv_id = "cafebabe-1111-2222-3333-444455556666"

    rows = [
        {
            "step_index": 1,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": "2026-11-23T01:00:00Z",
            "model": "gemini-4-neon-medium",
            "input_tokens": 10_000,
            "cache_read_tokens": 250_000,
            "output_tokens": 400,
        },
        {
            "step_index": 2,
            "type": "USER_INPUT",
            "status": "DONE",
            "created_at": "2026-11-23T01:01:00Z",
            "content": CANARY_CONTENT,
        },
        {
            "step_index": 3,
            "type": "CHECKPOINT",
            "status": "DONE",
            "created_at": "2026-11-23T01:01:05Z",
            "content": CANARY_CONTENT,
            "thinking": CANARY_THINKING,
            "tool_calls": [{"name": CANARY_TOOL}],
            "custom_secret": CANARY_EXTRA,
        },
    ]
    _write_transcript(data_dir, conv_id, [json.dumps(r) for r in rows])

    canaries = [CANARY_CONTENT, CANARY_THINKING, CANARY_TOOL, CANARY_EXTRA]
    parsed = load_all_transcripts(data_dir)
    assert len(parsed.records) == 1
    assert conv_id in parsed.latest_checkpoints
    assert parsed.latest_checkpoints[conv_id].step_index == 3

    parsed_repr = repr(parsed)
    for canary in canaries:
        assert canary not in parsed_repr

    report = build_usage_report(parsed, default_config(), data_dir)
    report_json = json.dumps(report.to_dict(), ensure_ascii=False)
    for canary in canaries:
        assert canary not in report_json

    assert main(["--data-dir", str(data_dir), "--config", str(cfg_path)]) == 0
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    for canary in canaries:
        assert canary not in combined


def _planner_row(created_at: str, step: int, inp: int, cache: int) -> str:
    return json.dumps(
        {
            "step_index": step,
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "created_at": created_at,
            "model": "gemini-4-neon-medium",
            "input_tokens": inp,
            "cache_read_tokens": cache,
            "output_tokens": 100,
        }
    )


def test_wal_only_metadata_is_visible_without_touching_live_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tempfile

    snap_root = tmp_path / "snap_tmp"
    snap_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(snap_root))

    data_dir = tmp_path / "antigravity" / "brain"
    conv_id = "55556666-aaaa-bbbb-cccc-000000000003"
    _write_transcript(data_dir, conv_id, [_planner_row("2026-11-23T08:00:00Z", 1, 12_000, 0)])

    canary_body = "CANARY_WAL_ONLY_BODY_SECRET"
    db_path = data_dir.parent / "conversation_summaries.db"
    writer = sqlite3.connect(db_path)
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text, preview text)")
        writer.execute(
            "CREATE TABLE conversations_fts (conversation_id text, chunk_index integer, archived integer,"
            " title text, user_body text, agent_body text)"
        )
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        # These rows live ONLY in the WAL (writer still open, autocheckpoint disabled).
        writer.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?)", (conv_id, "WAL 新标题", canary_body))
        writer.execute("INSERT INTO conversations_fts VALUES (?, -1, 1, 'WAL 新标题', '', '')", (conv_id,))
        writer.execute("INSERT INTO conversations_fts VALUES (?, 0, 0, '', ?, ?)", (conv_id, canary_body, canary_body))
        writer.commit()

        wal_path = db_path.with_name(db_path.name + "-wal")
        shm_path = db_path.with_name(db_path.name + "-shm")
        assert wal_path.stat().st_size > 0
        # Immutable read of the live file cannot see WAL-only rows (the original lag).
        uri = f"{db_path.as_uri()}?mode=ro&immutable=1"
        probe = sqlite3.connect(uri, uri=True)
        assert probe.execute("SELECT count(*) FROM conversation_summaries").fetchone()[0] == 0
        probe.close()

        before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in (db_path, wal_path, shm_path)}
        titles, archived = load_conversation_metadata(data_dir)
        after = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in (db_path, wal_path, shm_path)}
    finally:
        writer.close()

    assert titles == {conv_id: "WAL 新标题"}
    assert archived == {conv_id}
    assert canary_body not in repr((titles, archived))
    assert before == after, "live db / wal / shm must stay byte-for-byte untouched"
    assert list(snap_root.iterdir()) == [], "private snapshot dir must be deleted"


def test_cache_miss_alerts_exclude_archived_conversations(tmp_path: Path) -> None:
    data_dir = tmp_path / "brain"
    active_id = "77778888-aaaa-bbbb-cccc-000000000004"
    archived_id = "9999aaaa-aaaa-bbbb-cccc-000000000005"
    rows = [
        _planner_row("2026-11-23T08:00:00Z", 1, 40_000, 0),
        _planner_row("2026-11-23T08:05:00Z", 2, 40_000, 0),
    ]
    for cid in (active_id, archived_id):
        _write_transcript(data_dir, cid, rows)

    db_path = data_dir.parent / "conversation_summaries.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE conversations_fts (conversation_id text, chunk_index integer, archived integer,"
        " title text, user_body text, agent_body text)"
    )
    conn.execute("INSERT INTO conversations_fts VALUES (?, -1, 1, '', '', '')", (archived_id,))
    conn.commit()
    conn.close()

    report = build_usage_report(load_all_transcripts(data_dir), default_config(), data_dir)
    assert {a.conv_id for a in report.cache_miss_alerts} == {active_id}
    # Archived usage still counts in the totals.
    assert report.summary.steps == 4
