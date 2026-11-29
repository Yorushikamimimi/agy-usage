#!/usr/bin/env python3
"""Generate a FICTIONAL Antigravity-like data directory for screenshots and demos.

Nothing here comes from real logs: conversation IDs, titles, models and token counts are
invented, and timestamps are placed relative to "now" so the 5h / 7d windows are populated.

Usage:
    python3 scripts/make_demo_data.py [OUT_DIR]          # default: dist/demo-data
    AGY_DATA_DIR=<OUT_DIR>/brain agy-usage               # CLI on demo data
    AGY_DATA_DIR=<OUT_DIR>/brain open dist/AgyUsageBar.app   # (quit the real app first)
"""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Each session: (days_ago, local_hour, turns, start_ctx, growth, miss_turn).
# days_ago=None means "3.5 hours before now" (the active conversation).
CONVERSATIONS = [
    (1, "重构登录模块", "gemini-4-neon-high", False, [(1, 10, 6, 30_000, 6_000, None), (None, 0, 14, 60_000, 8_500, 9)]),
    (2, "周报自动生成脚本", "gemini-4-neon-medium", False, [(1, 15, 9, 20_000, 6_000, None), (4, 21, 5, 15_000, 5_000, None)]),
    (3, "接口文档整理", "gemini-4-hydrogen", False, [(2, 14, 12, 30_000, 9_000, None), (5, 11, 6, 20_000, 6_000, None)]),
    (4, "图片批量压缩工具", "gemini-4-neon-low", False, [(3, 20, 6, 15_000, 4_000, None), (6, 16, 5, 12_000, 4_000, None)]),
    (5, "数据库迁移排查", "gemini-4-neon-high", False, [(4, 14, 18, 40_000, 11_000, 11), (2, 22, 6, 25_000, 7_000, None)]),
    (6, "个人主页改版", "gemini-4-argon", False, [(5, 16, 10, 25_000, 7_000, None), (3, 10, 7, 20_000, 6_000, None)]),
    (7, "旧版部署脚本", "gemini-4-neon-medium", True, [(6, 10, 8, 18_000, 5_000, None)]),
]


def conv_id(n: int) -> str:
    return f"0000demo-0000-4000-8000-{n:012d}"


def build(out_dir: Path) -> Path:
    rng = random.Random(42)
    now = datetime.now(timezone.utc)
    local_now = datetime.now().astimezone()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    brain = out_dir / "brain"
    brain.mkdir(parents=True)

    db = sqlite3.connect(out_dir / "conversation_summaries.db")
    db.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text)")
    db.execute("CREATE TABLE conversations_fts (conversation_id text, chunk_index integer, archived integer)")

    for n, title, model, archived, sessions in CONVERSATIONS:
        cid = conv_id(n)
        rows: list[dict[str, object]] = []
        step = 0
        for days_ago, hour, turns, start_ctx, growth, miss_turn in sessions:
            if days_ago is None:
                t = now - timedelta(hours=3.5)
            else:
                day = (local_now - timedelta(days=days_ago)).replace(hour=hour, minute=rng.randint(0, 20))
                t = day.astimezone(timezone.utc)
            ctx = start_ctx
            for turn in range(1, turns + 1):
                rows.append({"step_index": step, "type": "USER_INPUT", "status": "DONE",
                             "created_at": t.isoformat().replace("+00:00", "Z")})
                step += 1
                t += timedelta(minutes=rng.randint(4, 14))
                new_tokens = rng.randint(1_500, 4_000)
                if turn == 1 or turn == miss_turn:
                    uncached, cached = ctx, 0
                else:
                    uncached, cached = new_tokens, ctx - new_tokens
                rows.append({
                    "step_index": step, "type": "PLANNER_RESPONSE", "status": "DONE",
                    "created_at": t.isoformat().replace("+00:00", "Z"), "model": model,
                    "input_tokens": uncached, "cache_read_tokens": cached,
                    "output_tokens": rng.randint(400, 1_400),
                })
                step += 1
                ctx += growth + rng.randint(-1_500, 1_500)
        t_path = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
        t_path.parent.mkdir(parents=True)
        t_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        db.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (cid, title))
        db.execute("INSERT INTO conversations_fts VALUES (?, -1, ?)", (cid, 1 if archived else 0))

    db.commit()
    db.close()
    return brain


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    out_dir = Path(sys.argv[1]).expanduser().resolve() if len(sys.argv) > 1 else root / "dist" / "demo-data"
    brain = build(out_dir)
    print(f"Demo data written. Use: AGY_DATA_DIR={brain}")


if __name__ == "__main__":
    main()
