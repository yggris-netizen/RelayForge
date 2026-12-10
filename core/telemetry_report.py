from __future__ import annotations

import argparse
import json
import math
import sqlite3
from pathlib import Path
from typing import Any


def percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return int(ordered[k])


def build_report(
    db_path: Path,
    task_id: str | None = None,
    recent_limit: int = 10,
) -> dict[str, Any]:
    if not db_path.exists():
        return {"error": f"Database not found: {db_path}"}

    where_clause = ""
    params: list[Any] = []
    if task_id:
        where_clause = " WHERE task_id = ?"
        params.append(task_id)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row

        usage_rows = conn.execute(
            f"""
            SELECT task_id, role, provider, model_name,
                   COALESCE(prompt_tokens, 0) AS prompt_tokens,
                   COALESCE(completion_tokens, 0) AS completion_tokens,
                   COALESCE(latency_ms, 0) AS latency_ms,
                   COALESCE(status_code, 0) AS status_code,
                   error_type, created_at
            FROM usage_log
            {where_clause}
            ORDER BY id ASC
            """,
            params,
        ).fetchall()

        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for r in usage_rows:
            key = (str(r["role"] or "unknown"), str(r["model_name"] or "unknown"))
            bucket = grouped.setdefault(
                key,
                {
                    "role": key[0],
                    "model_name": key[1],
                    "calls": 0,
                    "ok_calls": 0,
                    "error_calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "_latencies": [],
                },
            )
            bucket["calls"] += 1
            is_ok = (200 <= int(r["status_code"]) <= 299) and not r["error_type"]
            if is_ok:
                bucket["ok_calls"] += 1
            else:
                bucket["error_calls"] += 1
            p_tok = int(r["prompt_tokens"])
            c_tok = int(r["completion_tokens"])
            lat = int(r["latency_ms"])
            bucket["prompt_tokens"] += p_tok
            bucket["completion_tokens"] += c_tok
            bucket["total_tokens"] += p_tok + c_tok
            bucket["_latencies"].append(lat)

        model_stats: list[dict[str, Any]] = []
        for bucket in grouped.values():
            lats = bucket.pop("_latencies")
            calls = bucket["calls"]
            bucket["avg_latency_ms"] = int(sum(lats) / calls) if calls else 0
            bucket["p95_latency_ms"] = percentile(lats, 95.0)
            bucket["error_rate_pct"] = round((bucket["error_calls"] / calls) * 100.0, 1) if calls else 0.0
            model_stats.append(bucket)

        model_stats.sort(key=lambda x: (-x["calls"], x["role"], x["model_name"]))

        event_counts = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT event_type, COUNT(*) AS count
                FROM events
                {where_clause}
                GROUP BY event_type
                ORDER BY count DESC, event_type ASC
                """,
                params,
            ).fetchall()
        ]

        recent_events = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT id, task_id, event_type, source, role, model_name, payload_json, created_at
                FROM events
                {where_clause}
                ORDER BY id DESC
                LIMIT ?
                """,
                params + [recent_limit],
            ).fetchall()
        ]

        recent_checkpoints = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT id, task_id, git_commit, git_worktree, role, model_name, summary, created_at
                FROM checkpoints
                {where_clause}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                params + [recent_limit],
            ).fetchall()
        ]

    total_calls = sum(m["calls"] for m in model_stats)
    total_tokens = sum(m["total_tokens"] for m in model_stats)
    total_errors = sum(m["error_calls"] for m in model_stats)
    fallback_count = next((e["count"] for e in event_counts if e["event_type"] == "model_fallback_used"), 0)

    return {
        "db_path": str(db_path),
        "task_id_filter": task_id,
        "totals": {
            "calls": total_calls,
            "error_calls": total_errors,
            "fallbacks": fallback_count,
            "prompt_tokens": sum(m["prompt_tokens"] for m in model_stats),
            "completion_tokens": sum(m["completion_tokens"] for m in model_stats),
            "total_tokens": total_tokens,
        },
        "by_role_model": model_stats,
        "event_counts": event_counts,
        "recent_events": recent_events,
        "recent_checkpoints": recent_checkpoints,
    }


def print_human_report(report: dict[str, Any]) -> None:
    if "error" in report:
        print(f"ERROR: {report['error']}")
        return

    totals = report["totals"]
    print(f"Telemetry Report: {report['db_path']}")
    if report["task_id_filter"]:
        print(f"Filter task_id: {report['task_id_filter']}")
    print(
        f"Totals: calls={totals['calls']}, errors={totals['error_calls']}, "
        f"fallbacks={totals['fallbacks']}, tokens={totals['total_tokens']} "
        f"(in={totals['prompt_tokens']}, out={totals['completion_tokens']})"
    )

    print("\n--- By Role & Model ---")
    if not report["by_role_model"]:
        print("  (no usage_log entries yet)")
    for row in report["by_role_model"]:
        print(
            f"  [{row['role']}] {row['model_name']}: calls={row['calls']}, "
            f"err={row['error_calls']} ({row['error_rate_pct']}%), "
            f"tok={row['total_tokens']} ({row['prompt_tokens']}/{row['completion_tokens']}), "
            f"avg={row['avg_latency_ms']}ms, p95={row['p95_latency_ms']}ms"
        )

    print("\n--- Event Counts ---")
    if not report["event_counts"]:
        print("  (no events yet)")
    for ev in report["event_counts"]:
        print(f"  {ev['event_type']}: {ev['count']}")

    print("\n--- Recent Checkpoints ---")
    if not report["recent_checkpoints"]:
        print("  (no checkpoints yet)")
    for ck in report["recent_checkpoints"]:
        print(
            f"  {ck['id']} | commit={ck['git_commit'] or '-'} | "
            f"role={ck['role'] or '-'} @ {ck['model_name'] or '-'} | {ck['summary']}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="RelayForge telemetry & diagnostic report.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--task-id", default=None, help="Filter by task_id")
    parser.add_argument("--recent-limit", type=int, default=10)
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    args = parser.parse_args()

    db_path = args.project_dir.resolve() / "memory" / "workspace.db"
    report = build_report(db_path=db_path, task_id=args.task_id, recent_limit=args.recent_limit)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human_report(report)


if __name__ == "__main__":
    main()