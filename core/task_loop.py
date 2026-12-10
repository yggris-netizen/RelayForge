from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_CORE = Path(__file__).resolve().parent
if str(_CORE) not in sys.path:
    sys.path.insert(0, str(_CORE))

from mcp_workspace_server import search_workspace_fts
from memory_guard import check_memory_limits, log_guard_event
from runner import log_event, run_review_loop, run_single_role, update_handoff


OPEN_TASK_RE = re.compile(r"^(\s*-\s*)\[\s\]\s+(.+)$")


def ensure_knowledge_fts(db_path: Path) -> None:
    if not db_path.exists():
        return
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts
            USING fts5(doc_key UNINDEXED, source_file, title, body, tokenize='unicode61')
            """
        )
        conn.commit()


def sync_memory_to_fts(project_dir: Path) -> int:
    db_path = project_dir / "memory" / "workspace.db"
    if not db_path.exists():
        return 0

    ensure_knowledge_fts(db_path)
    candidates = [
        ("state", project_dir / "memory" / "STATE.md", "Project State"),
        ("handoff", project_dir / "memory" / "HANDOFF.md", "Latest Handoff"),
        ("decisions", project_dir / "memory" / "DECISIONS.md", "Architecture Decisions"),
    ]

    indexed = 0
    with sqlite3.connect(db_path) as conn:
        for key, path, title in candidates:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                continue
            conn.execute("DELETE FROM knowledge_fts WHERE doc_key = ?", (key,))
            conn.execute(
                """
                INSERT INTO knowledge_fts(doc_key, source_file, title, body)
                VALUES (?, ?, ?, ?)
                """,
                (key, str(path.relative_to(project_dir)), title, text[:8000]),
            )
            indexed += 1
        conn.commit()
    return indexed


def pick_next_open_task(state_path: Path) -> tuple[int, str] | None:
    if not state_path.exists():
        return None
    lines = state_path.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(lines):
        m = OPEN_TASK_RE.match(line)
        if m:
            return idx, m.group(2).strip()
    return None


def mark_task_done(state_path: Path, line_index: int) -> None:
    if not state_path.exists():
        return
    lines = state_path.read_text(encoding="utf-8").splitlines()
    if 0 <= line_index < len(lines):
        m = OPEN_TASK_RE.match(lines[line_index])
        if m:
            lines[line_index] = f"{m.group(1)}[x] {m.group(2)}"
            state_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_next_task(
    project_dir: Path,
    base_url: str | None = None,
    api_key: str | None = None,
    apply_edits: bool = True,
    max_fix_cycles: int = 2,
    auto_mark_done: bool = True,
    rollback_on_blocked: bool = False,
    mode_override: str | None = None,
    manual_provider: str | None = None,
    manual_model: str | None = None,
) -> str:
    state_path = project_dir / "memory" / "STATE.md"
    db_path = project_dir / "memory" / "workspace.db"

    sync_memory_to_fts(project_dir)
    mem_status = check_memory_limits(project_dir)
    if not mem_status["ok"]:
        log_guard_event(db_path, "memory_limit_exceeded", mem_status)

    picked = pick_next_open_task(state_path)
    if not picked:
        print("No open '- [ ]' tasks found in memory/STATE.md.")
        return "NO_OPEN_TASKS"

    line_idx, task_text = picked
    task_id_match = re.match(r"^([A-Z]+-\d+)\b", task_text)
    task_id = task_id_match.group(1) if task_id_match else f"STATE-L{line_idx + 1}"

    fts_hits = search_workspace_fts(db_path=db_path, query=task_text, limit=5)
    hits_summary = ""
    if fts_hits.get("mode") == "fts5" and fts_hits.get("results"):
        snippets = [
            f"[{r.get('source_file', 'fts')}] {str(r.get('body', ''))[:240].replace(chr(10), ' ')}"
            for r in fts_hits["results"][:3]
        ]
        hits_summary = "\nRelevant workspace memory (FTS5):\n" + "\n".join(f"- {s}" for s in snippets)

    enriched_task = f"{task_text}{hits_summary}"
    log_event(
        db_path=db_path,
        event_type="state_task_started",
        source="task_loop.py",
        role="Coder",
        task_id=task_id,
        payload={"state_line": line_idx + 1, "task": task_text},
    )

    run_single_role(
        project_dir=project_dir,
        role="Coder",
        task_prompt=enriched_task,
        base_url=base_url,
        api_key=api_key,
        task_id=task_id,
        apply_edits=apply_edits,
    )

    status = run_review_loop(
        project_dir=project_dir,
        task_prompt=task_text,
        base_url=base_url,
        api_key=api_key,
        task_id=task_id,
        max_fix_cycles=max_fix_cycles,
        rollback_on_blocked=rollback_on_blocked,
    )

    if status == "APPROVED":
        if auto_mark_done:
            mark_task_done(state_path, line_idx)
        update_handoff(
            project_dir=project_dir,
            objective=task_text,
            completed=f"Task {task_id} approved{' and marked [x] in memory/STATE.md' if auto_mark_done else ''}.",
            reason="Task passed tests and review.",
            next_step="Run task_loop.py again to pick next open task from memory/STATE.md.",
        )
        sync_memory_to_fts(project_dir)
    else:
        sync_memory_to_fts(project_dir)

    mem_status = check_memory_limits(project_dir)
    if not mem_status["ok"]:
        log_guard_event(db_path, "memory_limit_exceeded", mem_status)

    return status


def main() -> None:
    parser = argparse.ArgumentParser(description="RelayForge task loop driven by memory/STATE.md and FTS5.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--sync-only", action="store_true", help="Only sync STATE/HANDOFF/DECISIONS into FTS5")
    parser.add_argument("--no-apply", action="store_true", help="Do not apply SEARCH/REPLACE or diff edits")
    parser.add_argument("--no-mark-done", action="store_true", help="Do not mark task [x] on APPROVED")
    parser.add_argument("--max-fix-cycles", type=int, default=2)
    parser.add_argument("--rollback-on-blocked", action="store_true", help="Rollback to latest checkpoint if review hits max fix cycles")
    parser.add_argument("--base-url", default=None, help="Override provider base URL")
    parser.add_argument("--api-key", default=None, help="Override API key")
    parser.add_argument("--mode", default=None, help="Override routing mode (hybrid|local-first|cloud-first)")
    parser.add_argument("--provider", default=None, help="Override provider name")
    parser.add_argument("--model", default=None, help="Override model name")
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()
    if args.sync_only:
        count = sync_memory_to_fts(project_dir)
        print(f"Synced {count} memory document(s) into FTS5.")
        return

    result = run_next_task(
        project_dir=project_dir,
        base_url=args.base_url,
        api_key=args.api_key,
        apply_edits=not args.no_apply,
        max_fix_cycles=args.max_fix_cycles,
        auto_mark_done=not args.no_mark_done,
        rollback_on_blocked=args.rollback_on_blocked,
        mode_override=args.mode,
        manual_provider=args.provider,
        manual_model=args.model,
    )
    print(f"Task loop result: {result}")


if __name__ == "__main__":
    main()