from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def link_source_directory(src_dir: Path, source_repo: Path) -> str:
    target = source_repo.resolve()
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError(f"Source repo directory not found: {target}")

    if src_dir.exists() or src_dir.is_symlink():
        if src_dir.is_dir() and not src_dir.is_symlink():
            if any(src_dir.iterdir()):
                raise FileExistsError(f"Target src directory is not empty: {src_dir}")
            src_dir.rmdir()
        else:
            src_dir.unlink()

    if os.name == "nt":
        cmd = ["cmd", "/c", "mklink", "/J", str(src_dir), str(target)]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0:
            return f"junction:{target}"
        src_dir.symlink_to(target, target_is_directory=True)
        return f"symlink:{target}"

    src_dir.symlink_to(target, target_is_directory=True)
    return f"symlink:{target}"


def record_attach_event(project_dir: Path, source_info: str) -> None:
    db_path = project_dir / "memory" / "workspace.db"
    if not db_path.exists():
        return
    now = datetime.now(timezone.utc).isoformat()
    payload = json.dumps({"source": source_info, "project": project_dir.name}, ensure_ascii=False)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO events(task_id, event_type, source, role, model_name, payload_json, created_at)
            VALUES (NULL, 'source_repo_attached', 'attach_repo.py', NULL, NULL, ?, ?)
            """,
            (payload, now),
        )
        conn.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Attach external repository into projects/<name>/src.")
    parser.add_argument("project_dir", type=Path, help="Path to projects/<name>")
    parser.add_argument("source_repo", type=Path, help="Path to external source repository")
    args = parser.parse_args()

    proj = args.project_dir.resolve()
    if not proj.exists():
        raise FileNotFoundError(f"Project not found: {proj}")

    src_dir = proj / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    info = link_source_directory(src_dir, args.source_repo)
    record_attach_event(proj, info)
    print(f"Attached to {src_dir}: {info}")


if __name__ == "__main__":
    main()