from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 4)


def truncate_to_token_budget(text: str, max_tokens: int) -> tuple[str, bool]:
    if max_tokens <= 0:
        return "", bool(text)
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text, False
    keep_chars = max(0, max_chars - 64)
    clipped = text[:keep_chars].rstrip() + "\n... [TRUNCATED BY CONTEXT BUDGET GUARD] ..."
    return clipped, True


def log_guard_event(
    db_path: Path,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    if not db_path.exists():
        return
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO events(task_id, event_type, source, role, model_name, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                None,
                event_type,
                "memory_guard.py",
                None,
                None,
                json.dumps(payload, ensure_ascii=False),
                utc_now(),
            ),
        )
        conn.commit()


def check_memory_limits(
    project_dir: Path,
    state_max_lines: int = 50,
    agents_max_lines: int = 100,
) -> dict[str, Any]:
    state_path = project_dir / "memory" / "STATE.md"
    agents_path = project_dir / "AGENTS.md"

    state_lines = len(state_path.read_text(encoding="utf-8").splitlines()) if state_path.exists() else 0
    agents_lines = len(agents_path.read_text(encoding="utf-8").splitlines()) if agents_path.exists() else 0

    violations: list[str] = []
    if state_lines > state_max_lines:
        violations.append(f"STATE.md has {state_lines} lines (limit {state_max_lines})")
    if agents_lines > agents_max_lines:
        violations.append(f"AGENTS.md has {agents_lines} lines (limit {agents_max_lines})")

    return {
        "ok": len(violations) == 0,
        "state_lines": state_lines,
        "state_max_lines": state_max_lines,
        "agents_lines": agents_lines,
        "agents_max_lines": agents_max_lines,
        "violations": violations,
    }


def compact_state_file(
    project_dir: Path,
    max_lines: int = 50,
) -> dict[str, Any]:
    state_path = project_dir / "memory" / "STATE.md"
    db_path = project_dir / "memory" / "workspace.db"
    if not state_path.exists():
        return {"compacted": False, "reason": "STATE.md missing"}

    lines = state_path.read_text(encoding="utf-8").splitlines()
    if len(lines) <= max_lines:
        return {"compacted": False, "lines_before": len(lines), "lines_after": len(lines)}

    archive_path = project_dir / "memory" / "STATE_ARCHIVE.md"
    overflow = lines[max_lines - 1 :]
    with archive_path.open("a", encoding="utf-8") as af:
        af.write(f"\n## Archived {utc_now()}\n")
        af.write("\n".join(overflow) + "\n")

    kept = lines[: max_lines - 1]
    kept.append(f"- [note] Archived {len(overflow)} overflow line(s) to memory/STATE_ARCHIVE.md.")
    state_path.write_text("\n".join(kept[:max_lines]) + "\n", encoding="utf-8")

    log_guard_event(
        db_path=db_path,
        event_type="state_compacted",
        payload={
            "lines_before": len(lines),
            "lines_after": min(len(kept), max_lines),
            "archived_lines": len(overflow),
        },
    )
    return {
        "compacted": True,
        "lines_before": len(lines),
        "lines_after": min(len(kept), max_lines),
        "archived_lines": len(overflow),
        "archive_file": str(archive_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="RelayForge memory line-limit and context-budget guard.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--state-max-lines", type=int, default=50)
    parser.add_argument("--agents-max-lines", type=int, default=100)
    parser.add_argument("--compact-state", action="store_true", help="Compact STATE.md to max lines and archive overflow")
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()
    db_path = project_dir / "memory" / "workspace.db"

    status = check_memory_limits(
        project_dir=project_dir,
        state_max_lines=args.state_max_lines,
        agents_max_lines=args.agents_max_lines,
    )
    if not status["ok"]:
        log_guard_event(db_path, "memory_limit_exceeded", status)

    if args.compact_state and status["state_lines"] > args.state_max_lines:
        comp = compact_state_file(project_dir=project_dir, max_lines=args.state_max_lines)
        status["compaction"] = comp

    print(json.dumps(status, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()