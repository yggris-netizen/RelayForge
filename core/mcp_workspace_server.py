from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any


def _escape_fts_query(raw: str) -> str:
    tokens = [tok.strip('"').strip("'") for tok in raw.replace("-", " ").split() if tok.strip()]
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"' for t in tokens[:8])


def search_workspace_fts(db_path: Path, query: str, limit: int = 10) -> dict[str, Any]:
    if not db_path.exists():
        return {"error": f"Database not found: {db_path}", "results": []}

    limit = max(1, min(int(limit), 30))
    fts_expr = _escape_fts_query(query)
    if not fts_expr:
        return {"error": "Empty query", "results": []}

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        fts_table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%USING fts5%' LIMIT 1"
        ).fetchone()

        if fts_table:
            tbl_name = str(fts_table["name"])
            try:
                rows = conn.execute(
                    f"SELECT *, bm25({tbl_name}) AS rank_score FROM {tbl_name} WHERE {tbl_name} MATCH ? ORDER BY rank_score LIMIT ?",
                    (fts_expr, limit),
                ).fetchall()
                return {
                    "mode": "fts5",
                    "table": tbl_name,
                    "query": query,
                    "results": [dict(r) for r in rows],
                }
            except sqlite3.Error:
                pass

        # Fallback search across events and checkpoints if FTS table isn't populated
        like_pattern = f"%{query}%"
        event_rows = conn.execute(
            """
            SELECT id, task_id, event_type, source, role, model_name, payload_json, created_at
            FROM events
            WHERE payload_json LIKE ? OR event_type LIKE ? OR IFNULL(task_id, '') LIKE ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (like_pattern, like_pattern, like_pattern, limit),
        ).fetchall()
        ckpt_rows = conn.execute(
            """
            SELECT id, task_id, git_commit, role, model_name, summary, created_at
            FROM checkpoints
            WHERE summary LIKE ? OR IFNULL(task_id, '') LIKE ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (like_pattern, like_pattern, limit),
        ).fetchall()
        return {
            "mode": "like_fallback",
            "query": query,
            "events": [dict(r) for r in event_rows],
            "checkpoints": [dict(r) for r in ckpt_rows],
        }


def get_workspace_telemetry(db_path: Path, recent_limit: int = 10) -> dict[str, Any]:
    if not db_path.exists():
        return {"error": f"Database not found: {db_path}"}

    recent_limit = max(1, min(int(recent_limit), 50))
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        usage_summary = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    role,
                    model_name,
                    COUNT(*) AS calls,
                    SUM(CASE WHEN status_code BETWEEN 200 AND 299 THEN 1 ELSE 0 END) AS ok_calls,
                    SUM(COALESCE(prompt_tokens, 0)) AS prompt_tokens,
                    SUM(COALESCE(completion_tokens, 0)) AS completion_tokens,
                    CAST(AVG(COALESCE(latency_ms, 0)) AS INT) AS avg_latency_ms
                FROM usage_log
                GROUP BY role, model_name
                ORDER BY calls DESC
                """
            ).fetchall()
        ]
        recent_events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, task_id, event_type, source, role, model_name, payload_json, created_at
                FROM events
                ORDER BY id DESC
                LIMIT ?
                """,
                (recent_limit,),
            ).fetchall()
        ]
        recent_checkpoints = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, task_id, git_commit, git_worktree, role, model_name, summary, created_at
                FROM checkpoints
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (recent_limit,),
            ).fetchall()
        ]

    return {
        "db_path": str(db_path),
        "usage_summary": usage_summary,
        "recent_events": recent_events,
        "recent_checkpoints": recent_checkpoints,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_workspace_fts",
        "description": "Search RelayForge project workspace.db using FTS5 (with fallback to events/checkpoints).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_dir": {
                    "type": "string",
                    "description": "Path to project directory, e.g. C:\\Projects\\RelayForge\\projects\\demo-app",
                },
                "query": {
                    "type": "string",
                    "description": "Search keywords or terms",
                },
                "limit": {
                    "type": "integer",
                    "default": 10,
                    "description": "Max results (1..30)",
                },
            },
            "required": ["project_dir", "query"],
        },
    },
    {
        "name": "get_workspace_telemetry",
        "description": "Get token usage, latency, fallback/error events, and checkpoints from workspace.db.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_dir": {
                    "type": "string",
                    "description": "Path to project directory, e.g. C:\\Projects\\RelayForge\\projects\\demo-app",
                },
                "recent_limit": {
                    "type": "integer",
                    "default": 10,
                    "description": "Recent events/checkpoints count (1..50)",
                },
            },
            "required": ["project_dir"],
        },
    },
]


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    msg_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "relayforge-workspace-mcp", "version": "0.1.0"},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {"tools": TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name")
        args = params.get("arguments") or {}
        project_dir = Path(str(args.get("project_dir", ""))).resolve()
        db_path = project_dir / "memory" / "workspace.db"

        try:
            if tool_name == "search_workspace_fts":
                payload = search_workspace_fts(
                    db_path=db_path,
                    query=str(args.get("query", "")),
                    limit=int(args.get("limit", 10)),
                )
            elif tool_name == "get_workspace_telemetry":
                payload = get_workspace_telemetry(
                    db_path=db_path,
                    recent_limit=int(args.get("recent_limit", 10)),
                )
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }

            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(payload, ensure_ascii=False, indent=2),
                        }
                    ]
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    if msg_id is not None:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
    return None


def main() -> None:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        resp = handle_request(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()