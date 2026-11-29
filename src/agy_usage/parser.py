"""Read-only transcript.jsonl parser with strict metadata-only field whitelist."""

from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from agy_usage import ALLOWED_FIELDS

ALLOWED_FIELDS_SET: frozenset[str] = frozenset(ALLOWED_FIELDS)
TRANSCRIPT_REL_PATH = Path(".system_generated") / "logs" / "transcript.jsonl"


@dataclass(frozen=True, slots=True)
class StepRecord:
    """Single parsed PLANNER_RESPONSE metadata record (strictly zero body data)."""

    conv_id: str
    step_index: int
    planner_turn_index: int
    status: str
    created_at: datetime
    model: str
    uncached_input: int
    cache_read: int
    output: int

    @property
    def step_context(self) -> int:
        """Total prompt context sent in this step: uncached input + cache read."""
        return self.uncached_input + self.cache_read

    @property
    def step_total(self) -> int:
        """Total tokens processed in this step."""
        return self.uncached_input + self.cache_read + self.output

    @property
    def cache_hit_rate(self) -> float:
        """Cache hit ratio over step_context."""
        ctx = self.step_context
        return (self.cache_read / ctx) if ctx > 0 else 0.0


@dataclass(frozen=True, slots=True)
class CheckpointInfo:
    """Metadata for a compaction checkpoint record."""

    step_index: int
    created_at: datetime


@dataclass(slots=True)
class ParseResult:
    """Aggregated parse output across all discovered transcript.jsonl files."""

    records: list[StepRecord] = field(default_factory=list)
    file_count: int = 0
    conversation_mtimes: dict[str, float] = field(default_factory=dict)
    titles: dict[str, str] = field(default_factory=dict)
    archived_conv_ids: set[str] = field(default_factory=set)
    latest_checkpoints: dict[str, CheckpointInfo] = field(default_factory=dict)
    skipped_lines: int = 0
    unreadable_files: int = 0


def _is_finite_number(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _clamp_non_neg_int(val: object) -> int:
    if _is_finite_number(val):
        return max(0, int(val))  # type: ignore[arg-type]
    return 0


def _parse_utc_timestamp(val: object) -> datetime | None:
    if not isinstance(val, str):
        return None
    text = val.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_model(val: object) -> str:
    if isinstance(val, str):
        cleaned = val.strip()
        if cleaned:
            return cleaned
    return "unknown"


def discover_transcripts(data_dir: Path) -> list[tuple[str, Path]]:
    """Find <conv_id>/.system_generated/logs/transcript.jsonl directly under data_dir."""
    root = data_dir.expanduser()
    if not root.is_dir():
        return []

    found: list[tuple[str, Path]] = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return []

    for entry in entries:
        if not entry.is_dir():
            continue
        transcript = entry / TRANSCRIPT_REL_PATH
        if transcript.is_file():
            found.append((entry.name, transcript))
    return found


def _parse_transcript_with_checkpoints(
    path: Path, conv_id: str
) -> tuple[list[StepRecord], CheckpointInfo | None, int]:
    """Stream-parse one transcript.jsonl using strict field whitelist extraction."""
    records: list[StepRecord] = []
    latest_checkpoint: CheckpointInfo | None = None
    skipped_lines = 0
    turn_index = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue

            try:
                raw = json.loads(stripped)
            except (json.JSONDecodeError, ValueError):
                skipped_lines += 1
                continue

            if not isinstance(raw, dict):
                del raw
                skipped_lines += 1
                continue

            # Privacy boundary: extract ONLY whitelisted metadata and immediately discard raw.
            meta = {key: raw.get(key) for key in ALLOWED_FIELDS_SET}
            del raw

            rec_type = meta.get("type")
            if rec_type == "CHECKPOINT":
                cp_created_at = _parse_utc_timestamp(meta.get("created_at"))
                raw_status = meta.get("status")
                status_upper = raw_status.strip().upper() if isinstance(raw_status, str) else ""
                if cp_created_at is not None and status_upper != "ERROR":
                    raw_step = meta.get("step_index")
                    cp_step_index = int(raw_step) if _is_finite_number(raw_step) else 0  # type: ignore[arg-type]
                    candidate = CheckpointInfo(step_index=cp_step_index, created_at=cp_created_at)
                    if latest_checkpoint is None or (
                        candidate.created_at,
                        candidate.step_index,
                    ) >= (latest_checkpoint.created_at, latest_checkpoint.step_index):
                        latest_checkpoint = candidate
                continue

            if rec_type != "PLANNER_RESPONSE":
                continue

            has_tokens = any(
                _is_finite_number(meta.get(k))
                for k in ("input_tokens", "cache_read_tokens", "output_tokens")
            )
            if not has_tokens:
                continue

            created_at = _parse_utc_timestamp(meta.get("created_at"))
            if created_at is None:
                skipped_lines += 1
                continue

            raw_step = meta.get("step_index")
            step_index = int(raw_step) if _is_finite_number(raw_step) else 0  # type: ignore[arg-type]
            raw_status = meta.get("status")
            status = raw_status.strip() if isinstance(raw_status, str) and raw_status.strip() else "UNKNOWN"

            turn_index += 1
            records.append(
                StepRecord(
                    conv_id=conv_id,
                    step_index=step_index,
                    planner_turn_index=turn_index,
                    status=status,
                    created_at=created_at,
                    model=_normalize_model(meta.get("model")),
                    uncached_input=_clamp_non_neg_int(meta.get("input_tokens")),
                    cache_read=_clamp_non_neg_int(meta.get("cache_read_tokens")),
                    output=_clamp_non_neg_int(meta.get("output_tokens")),
                )
            )

    return records, latest_checkpoint, skipped_lines


def parse_transcript_file(path: Path, conv_id: str) -> tuple[list[StepRecord], int]:
    """Stream-parse one transcript.jsonl using strict field whitelist extraction."""
    records, _, skipped_lines = _parse_transcript_with_checkpoints(path, conv_id)
    return records, skipped_lines


def _query_metadata(uri: str) -> tuple[dict[str, str], set[str]]:
    """Query ONLY conversation_id/title and archived flags from one SQLite URI (zero body columns)."""
    titles: dict[str, str] = {}
    archived_ids: set[str] = set()
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=0.2)

        try:
            rows = conn.execute(
                "SELECT conversation_id, title FROM conversation_summaries WHERE title IS NOT NULL AND title != ''"
            )
            for conv_id, title in rows:
                if isinstance(conv_id, str) and isinstance(title, str):
                    cid = conv_id.strip()
                    ttl = title.strip()
                    if cid and ttl:
                        titles[cid] = ttl
        except sqlite3.Error:
            pass

        try:
            archived_rows = conn.execute(
                "SELECT conversation_id FROM conversations_fts WHERE chunk_index = -1 AND archived IN (1, '1')"
            )
            for (conv_id,) in archived_rows:
                if isinstance(conv_id, str):
                    cid = conv_id.strip()
                    if cid:
                        archived_ids.add(cid)
        except sqlite3.Error:
            pass
    except (sqlite3.Error, OSError):
        return {}, set()
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return titles, archived_ids


def _query_metadata_from_private_copy(db_path: Path, wal_path: Path) -> tuple[dict[str, str], set[str]] | None:
    """Snapshot db + db-wal into a private 0700 temp dir, query metadata, then delete the snapshot.

    `immutable=1` on the live file ignores the WAL, so recently changed titles/archived flags
    stay invisible until Antigravity checkpoints. Reading a private copy sees the WAL without
    ever writing to (or taking locks inside) ~/.gemini/antigravity/. Returns None on any failure
    so the caller can fall back to the immutable read of the live file.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="agy-usage-meta-"))
    try:
        os.chmod(tmp_dir, 0o700)
        copy_db = tmp_dir / "snapshot.db"
        # The two copies are not atomic; a checkpoint landing in the few-ms gap could yield an
        # inconsistent snapshot. SQLite then errors or returns nothing and we fall back below.
        shutil.copyfile(wal_path, tmp_dir / "snapshot.db-wal")
        shutil.copyfile(db_path, copy_db)
        result = _query_metadata(f"{copy_db.as_uri()}?mode=rw")
        return result if (result[0] or result[1]) else None
    except (OSError, sqlite3.Error):
        return None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def load_conversation_metadata(data_dir: Path) -> tuple[dict[str, str], set[str]]:
    """Read-only lookup of conversation titles and archived flags (zero body columns).

    The live database is never opened for writing: when a non-empty WAL exists it is read via a
    short-lived private snapshot; otherwise (or if the snapshot fails) via `mode=ro&immutable=1`.
    """
    db_path = data_dir.expanduser().resolve().parent / "conversation_summaries.db"
    if not db_path.is_file():
        return {}, set()

    wal_path = db_path.with_name(db_path.name + "-wal")
    try:
        has_wal = wal_path.is_file() and wal_path.stat().st_size > 0
    except OSError:
        has_wal = False
    if has_wal:
        snapshot = _query_metadata_from_private_copy(db_path, wal_path)
        if snapshot is not None:
            return snapshot
    return _query_metadata(f"{db_path.as_uri()}?mode=ro&immutable=1")


def load_conversation_titles(data_dir: Path) -> dict[str, str]:
    """Read-only, immutable lookup of conversation titles (zero body columns)."""
    titles, _ = load_conversation_metadata(data_dir)
    return titles


def load_all_transcripts(data_dir: Path) -> ParseResult:
    """Discover and parse all transcript files read-only under data_dir."""
    files = discover_transcripts(data_dir)
    titles, archived_conv_ids = load_conversation_metadata(data_dir) if files else ({}, set())
    result = ParseResult(
        file_count=len(files),
        titles=titles,
        archived_conv_ids=archived_conv_ids,
    )

    for conv_id, transcript_path in files:
        try:
            mtime = transcript_path.stat().st_mtime
            recs, latest_cp, skipped = _parse_transcript_with_checkpoints(transcript_path, conv_id)
        except OSError:
            result.unreadable_files += 1
            continue

        result.conversation_mtimes[conv_id] = mtime
        if latest_cp is not None:
            result.latest_checkpoints[conv_id] = latest_cp
        result.records.extend(recs)
        result.skipped_lines += skipped

    return result
