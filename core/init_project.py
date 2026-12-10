from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'todo'
        CHECK (status IN ('todo', 'in_progress', 'review', 'blocked', 'done')),
    assigned_role TEXT NOT NULL DEFAULT 'Coder',
    priority INTEGER NOT NULL DEFAULT 2,
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id TEXT PRIMARY KEY,
    task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    git_commit TEXT,
    git_worktree TEXT,
    role TEXT NOT NULL,
    model_name TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    source TEXT NOT NULL,
    role TEXT,
    model_name TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
    role TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status_code INTEGER NOT NULL DEFAULT 200,
    error_type TEXT,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    doc_type,
    ref_id,
    title,
    body,
    tokenize = 'unicode61'
);

CREATE TRIGGER IF NOT EXISTS trg_tasks_ai AFTER INSERT ON tasks BEGIN
    INSERT INTO memory_fts(doc_type, ref_id, title, body)
    VALUES ('task', NEW.id, NEW.title, NEW.acceptance_criteria || ' status:' || NEW.status);
END;

CREATE TRIGGER IF NOT EXISTS trg_tasks_au AFTER UPDATE ON tasks BEGIN
    DELETE FROM memory_fts WHERE doc_type = 'task' AND ref_id = OLD.id;
    INSERT INTO memory_fts(doc_type, ref_id, title, body)
    VALUES ('task', NEW.id, NEW.title, NEW.acceptance_criteria || ' status:' || NEW.status);
END;

CREATE TRIGGER IF NOT EXISTS trg_checkpoints_ai AFTER INSERT ON checkpoints BEGIN
    INSERT INTO memory_fts(doc_type, ref_id, title, body)
    VALUES ('checkpoint', NEW.id, NEW.role || ' @ ' || NEW.model_name, NEW.summary);
END;

CREATE TRIGGER IF NOT EXISTS trg_events_ai AFTER INSERT ON events BEGIN
    INSERT INTO memory_fts(doc_type, ref_id, title, body)
    VALUES ('event', CAST(NEW.id AS TEXT), NEW.event_type || ' (' || NEW.source || ')', NEW.payload_json);
END;

CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_events_task_time ON events(task_id, created_at);
CREATE INDEX IF NOT EXISTS idx_usage_model_time ON usage_log(model_name, created_at);
"""


def validate_project_name(name: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,62}", name):
        raise ValueError(
            f"Invalid project name '{name}'. Use lowercase [a-z0-9_-], length 2..63."
        )
    return name


def render_template(template_path: Path, replacements: dict[str, str]) -> str:
    content = template_path.read_text(encoding="utf-8")
    for key, value in replacements.items():
        content = content.replace(f"{{{{{key}}}}}", value)
    return content


def init_db(db_path: Path, project_name: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute(
            """
            INSERT OR IGNORE INTO events(task_id, event_type, source, role, model_name, payload_json, created_at)
            VALUES (?, 'project_initialized', 'init_project.py', 'Architect', NULL, ?, ?)
            """,
            (None, json.dumps({"project": project_name}), now),
        )
        conn.commit()


def create_project(
    root_dir: Path,
    project_name: str,
    source_repo: str | Path | None = None,
    routing_mode: str | None = None,
) -> Path:
    project_name = validate_project_name(project_name)
    project_dir = root_dir / "projects" / project_name
    if project_dir.exists():
        raise FileExistsError(f"Project already exists: {project_dir}")

    for sub in ("prompts", "skills", "memory", "src/tests"):
        (project_dir / sub).mkdir(parents=True, exist_ok=False)

    templates_dir = root_dir / "shared" / "templates"
    now_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    replacements = {
        "PROJECT_NAME": project_name,
        "DATE": now_date,
    }

    env_lines = [
        "# Project-isolated secrets (never commit)",
        "OPENROUTER_API_KEY=",
        "DEEPSEEK_API_KEY=",
        "DASHSCOPE_API_KEY=",
        "GEMINI_API_KEY=",
        "GROQ_API_KEY=",
        "MISTRAL_API_KEY=",
        "NVIDIA_API_KEY=",
        "LITELLM_MASTER_KEY=sk-local-relayforge",
    ]
    (project_dir / ".env").write_text("\n".join(env_lines) + "\n", encoding="utf-8")

    file_map = {
        "AGENTS.md.tmpl": project_dir / "AGENTS.md",
        "roomodes.json.tmpl": project_dir / ".roomodes",
        "project.yaml.tmpl": project_dir / "project.yaml",
        "STATE.md.tmpl": project_dir / "memory" / "STATE.md",
        "HANDOFF.md.tmpl": project_dir / "memory" / "HANDOFF.md",
        "DECISIONS.md.tmpl": project_dir / "memory" / "DECISIONS.md",
    }
    for tmpl_name, target_path in file_map.items():
        tmpl_file = templates_dir / tmpl_name
        target_path.write_text(
            render_template(tmpl_file, replacements),
            encoding="utf-8",
        )

    default_skill = root_dir / "shared" / "skills" / "diff-only-edit" / "SKILL.md"
    if default_skill.exists():
        dst_skill_dir = project_dir / "skills" / "diff-only-edit"
        dst_skill_dir.mkdir(parents=True, exist_ok=True)
        (dst_skill_dir / "SKILL.md").write_text(
            default_skill.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

    if source_repo:
        src_path = Path(source_repo)
        cfg_file = project_dir / "project.yaml"
        if cfg_file.exists():
            cfg_txt = cfg_file.read_text(encoding="utf-8")
            if re.search(r"(?m)^source_repo:\s*.*$", cfg_txt):
                cfg_txt = re.sub(r"(?m)^source_repo:\s*.*$", f"source_repo: {src_path}", cfg_txt, count=1)
            else:
                cfg_txt = cfg_txt.rstrip() + f"\nsource_repo: {src_path}\n"
            cfg_file.write_text(cfg_txt, encoding="utf-8")

    if routing_mode:
        cfg_file = project_dir / "project.yaml"
        if cfg_file.exists():
            cfg_txt = cfg_file.read_text(encoding="utf-8")
            if re.search(r"(?m)^(\s*mode:\s*).+$", cfg_txt):
                cfg_txt = re.sub(r"(?m)^(\s*mode:\s*).+$", rf'\1"{routing_mode}"', cfg_txt, count=1)
            cfg_file.write_text(cfg_txt, encoding="utf-8")

    init_db(project_dir / "memory" / "workspace.db", project_name)
    return project_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize a RelayForge project.")
    parser.add_argument("name", help="Project slug, e.g. billing-api")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="RelayForge root directory",
    )
    parser.add_argument(
        "--source-repo",
        default=None,
        help="Optional path to external source repository",
    )
    parser.add_argument(
        "--routing-mode",
        choices=["hybrid", "local-first", "cloud-first"],
        default=None,
        help="Optional initial routing mode",
    )
    args = parser.parse_args()
    created = create_project(
        args.root,
        args.name,
        source_repo=args.source_repo,
        routing_mode=args.routing_mode,
    )
    print(f"Initialized project at: {created}")


if __name__ == "__main__":
    main()