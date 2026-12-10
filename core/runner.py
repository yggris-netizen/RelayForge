from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_CORE = Path(__file__).resolve().parent
if str(_CORE) not in sys.path:
    sys.path.insert(0, str(_CORE))

from context_compiler import compile_context
from diff_applier import apply_patch_text
from model_router import build_role_routes, load_dotenv_file


@dataclass(frozen=True)
class RouteCandidate:
    provider: str
    base_url: str
    model: str
    api_key: str
    max_output_tokens: int
    profile: str
    is_fallback: bool = False


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_project_env(project_dir: Path) -> dict[str, str]:
    return load_dotenv_file(project_dir / ".env")


def log_event(
    db_path: Path,
    event_type: str,
    source: str,
    role: str | None = None,
    model_name: str | None = None,
    task_id: str | None = None,
    payload: dict[str, Any] | None = None,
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
                task_id,
                event_type,
                source,
                role,
                model_name,
                json.dumps(payload or {}, ensure_ascii=False),
                utc_now(),
            ),
        )
        conn.commit()


def log_usage(
    db_path: Path,
    role: str,
    provider: str,
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
    status_code: int,
    error_type: str | None = None,
    task_id: str | None = None,
) -> None:
    if not db_path.exists():
        return
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO usage_log(
                task_id, role, provider, model_name,
                prompt_tokens, completion_tokens, latency_ms,
                status_code, error_type, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                role,
                provider,
                model_name,
                prompt_tokens,
                completion_tokens,
                latency_ms,
                status_code,
                error_type,
                utc_now(),
            ),
        )
        conn.commit()


def create_checkpoint(
    db_path: Path,
    role: str,
    model_name: str,
    summary: str,
    task_id: str | None = None,
    project_dir: Path | None = None,
) -> str:
    ckpt_id = f"CKPT-{int(time.time() * 1000)}"
    git_commit: str | None = None
    if project_dir:
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                git_commit = proc.stdout.strip() or None
        except OSError:
            git_commit = None

    if db_path.exists():
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                """
                INSERT INTO checkpoints(id, task_id, git_commit, git_worktree, role, model_name, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ckpt_id,
                    task_id,
                    git_commit,
                    str(project_dir) if project_dir else None,
                    role,
                    model_name,
                    summary[:500],
                    utc_now(),
                ),
            )
            conn.commit()
    return ckpt_id


def call_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    timeout_sec: int = 90,
) -> tuple[str, int, int, int, int, str | None]:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }
    headers = {"Content-Type": "application/json"}
    if api_key and api_key != "local-no-key":
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8")
            latency = int((time.perf_counter() - t0) * 1000)
            data = json.loads(raw)
            msg = data["choices"][0]["message"]
            content = (msg.get("content") or "").strip()
            if not content:
                reasoning_txt = (msg.get("reasoning") or msg.get("reasoning_content") or "").strip()
                if reasoning_txt:
                    content = f"[reasoning-fallback]\n{reasoning_txt}"
            usage = data.get("usage") or {}
            p_tok = int(usage.get("prompt_tokens", 0) or 0)
            c_tok = int(usage.get("completion_tokens", 0) or 0)
            return content, p_tok, c_tok, latency, resp.status, None
    except urllib.error.HTTPError as exc:
        latency = int((time.perf_counter() - t0) * 1000)
        body = exc.read().decode("utf-8", errors="replace")[:300]
        return "", 0, 0, latency, exc.code, f"HTTP_{exc.code}: {body}"
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
        latency = int((time.perf_counter() - t0) * 1000)
        return "", 0, 0, latency, 599, f"{type(exc).__name__}: {exc}"


def resolve_candidates(
    project_dir: Path,
    role: str,
    base_url_override: str | None = None,
    api_key_override: str | None = None,
    mode_override: str | None = None,
    manual_provider: str | None = None,
    manual_model: str | None = None,
) -> list[RouteCandidate]:
    routes = build_role_routes(
        project_dir=project_dir,
        role=role,
        mode_override=mode_override,
        base_url_override=base_url_override,
        manual_provider=manual_provider,
        manual_model=manual_model,
    )
    candidates: list[RouteCandidate] = []
    for r in routes:
        key = api_key_override if api_key_override else r.api_key
        candidates.append(
            RouteCandidate(
                provider=r.provider,
                base_url=r.base_url,
                model=r.model,
                api_key=key,
                max_output_tokens=r.max_output_tokens,
                profile=r.profile,
                is_fallback=r.is_fallback,
            )
        )
    if candidates:
        return candidates
    env_vars = load_project_env(project_dir)
    fallback_url = (
        base_url_override
        or os.environ.get("LITELLM_BASE_URL")
        or env_vars.get("LITELLM_BASE_URL")
        or "http://localhost:4000/v1"
    )
    fallback_key = (
        api_key_override
        or os.environ.get("LITELLM_MASTER_KEY")
        or env_vars.get("LITELLM_MASTER_KEY")
        or "sk-local-relayforge"
    )
    return [
        RouteCandidate(
            provider="litellm",
            base_url=fallback_url,
            model="default",
            api_key=fallback_key,
            max_output_tokens=1200,
            profile="compact",
            is_fallback=False,
        )
    ]


def invoke_candidates(
    db_path: Path,
    task_id: str | None,
    role: str,
    candidates: list[RouteCandidate],
    system_prompt: str,
    user_prompt: str,
) -> tuple[str, str]:
    last_err = "No model candidate configured"

    for idx, cand in enumerate(candidates):
        content, p_tok, c_tok, latency, status, err = call_chat_completion(
            base_url=cand.base_url,
            api_key=cand.api_key,
            model=cand.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=cand.max_output_tokens,
        )
        log_usage(
            db_path=db_path,
            role=role,
            provider=cand.provider,
            model_name=cand.model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=latency,
            status_code=status,
            error_type=err,
            task_id=task_id,
        )
        if not err and content.strip():
            if idx > 0 or cand.is_fallback:
                prev_label = (
                    f"{candidates[idx - 1].provider}/{candidates[idx - 1].model}"
                    if idx > 0
                    else "primary"
                )
                log_event(
                    db_path,
                    event_type="model_fallback_used",
                    source="runner.py",
                    role=role,
                    model_name=cand.model,
                    task_id=task_id,
                    payload={
                        "from_model": prev_label,
                        "to_model": f"{cand.provider}/{cand.model}",
                    },
                )
            return content, cand.model

        last_err = err or "Empty response"
        log_event(
            db_path,
            event_type="model_call_failed",
            source="runner.py",
            role=role,
            model_name=cand.model,
            task_id=task_id,
            payload={
                "provider": cand.provider,
                "status": status,
                "error": last_err,
                "attempt": idx + 1,
            },
        )
        if status == 429:
            time.sleep(2)

    raise RuntimeError(f"All model candidates failed for role {role}: {last_err}")


def get_git_diff(project_dir: Path) -> str:
    parts: list[str] = []
    try:
        proc = subprocess.run(
            ["git", "diff", "HEAD"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts.append(proc.stdout)
        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if status_proc.returncode == 0:
            for line in status_proc.stdout.splitlines():
                if line.startswith("?? "):
                    rel = line[3:].strip().strip('"')
                    p = (project_dir / rel).resolve()
                    if p.is_file() and ".git" not in p.parts and "memory" not in p.parts:
                        content = p.read_text(encoding="utf-8", errors="replace")
                        lines_list = content.splitlines()
                        body = "\n".join("+" + l for l in lines_list)
                        parts.append(f"--- /dev/null\n+++ b/{rel}\n@@ -0,0 +1,{len(lines_list)} @@\n{body}")
    except OSError:
        pass
    return "\n".join(parts)


def run_pytest(project_dir: Path) -> tuple[bool, str]:
    tests_dir = project_dir / "src" / "tests"
    has_tests = (tests_dir.exists() and any(tests_dir.rglob("test_*.py"))) or any(
        p.name.startswith("test_") and p.suffix == ".py" for p in project_dir.glob("test_*.py")
    )
    if not has_tests:
        return True, "No test_*.py found in src/tests or project root; skipped pytest."

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        combined = (proc.stdout + "\n" + proc.stderr).strip()
        return proc.returncode == 0, combined
    except OSError as exc:
        return False, f"Failed to execute pytest: {exc}"


def update_handoff(project_dir: Path, objective: str, completed: str, reason: str, next_step: str) -> None:
    handoff_path = project_dir / "memory" / "HANDOFF.md"
    content = (
        f"# Handoff: {project_dir.name}\n"
        f"Timestamp: {utc_now()}\n\n"
        f"## Objective\n- {objective}\n\n"
        f"## Completed So Far\n- {completed}\n\n"
        f"## Reason for Switch\n- {reason}\n\n"
        f"## Next Step\n- {next_step}\n"
    )
    handoff_path.write_text(content, encoding="utf-8")


def run_single_role(
    project_dir: Path,
    role: str,
    task_prompt: str,
    base_url: str | None = None,
    api_key: str | None = None,
    task_id: str | None = None,
    apply_edits: bool = False,
    diff_text: str = "",
    test_output: str = "",
    mode_override: str | None = None,
    manual_provider: str | None = None,
    manual_model: str | None = None,
) -> tuple[str, str]:
    candidates = resolve_candidates(
        project_dir=project_dir,
        role=role,
        base_url_override=base_url,
        api_key_override=api_key,
        mode_override=mode_override,
        manual_provider=manual_provider,
        manual_model=manual_model,
    )
    profile = candidates[0].profile
    db_path = project_dir / "memory" / "workspace.db"

    packet = compile_context(
        project_dir=project_dir,
        role=role,
        task_prompt=task_prompt,
        profile=profile,
        max_tokens=4000 if profile == "full" else 2600,
        active_skills=["diff-only-edit"] if role == "Coder" else [],
        diff_text=diff_text,
        test_output=test_output,
    )

    response_text, used_model = invoke_candidates(
        db_path=db_path,
        task_id=task_id,
        role=role,
        candidates=candidates,
        system_prompt=str(packet["system"]),
        user_prompt=str(packet["user"]),
    )

    if role == "Coder" and apply_edits:
        if "<<<<<<< SEARCH" in response_text or ("@@ " in response_text and "--- " in response_text):
            try:
                edits = apply_patch_text(project_dir, response_text, dry_run=False)
            except (ValueError, OSError) as exc:
                log_event(
                    db_path,
                    event_type="patch_apply_failed",
                    source="runner.py",
                    role=role,
                    model_name=used_model,
                    task_id=task_id,
                    payload={"error": str(exc)},
                )
                return f"[patch-error] {exc}\n{response_text}", used_model
            log_event(
                db_path,
                event_type="patch_applied",
                source="runner.py",
                role=role,
                model_name=used_model,
                task_id=task_id,
                payload={"files": [e.file_path for e in edits]},
            )
            create_checkpoint(
                db_path=db_path,
                role=role,
                model_name=used_model,
                summary=f"Applied {len(edits)} edit(s): {', '.join(e.file_path for e in edits)}",
                task_id=task_id,
                project_dir=project_dir,
            )

    return response_text, used_model


def rollback_to_latest_checkpoint(
    project_dir: Path,
    task_id: str | None = None,
) -> dict[str, Any]:
    db_path = project_dir / "memory" / "workspace.db"
    ckpt_id: str | None = None
    git_commit: str | None = None

    if db_path.exists():
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """
                SELECT id, git_commit, summary, created_at
                FROM checkpoints
                WHERE git_commit IS NOT NULL AND git_commit != ''
                ORDER BY created_at DESC
                LIMIT 1
                """
            ).fetchone()
            if row:
                ckpt_id = str(row["id"])
                git_commit = str(row["git_commit"])

    rolled_back = False
    detail = "No checkpoint with git_commit found."

    if git_commit:
        try:
            reset_proc = subprocess.run(
                ["git", "reset", "--hard", git_commit],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            clean_proc = subprocess.run(
                ["git", "clean", "-fd", "-e", "memory/"],
                cwd=project_dir,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            rolled_back = reset_proc.returncode == 0
            detail = (
                f"git reset --hard {git_commit} (rc={reset_proc.returncode}), "
                f"git clean (rc={clean_proc.returncode})"
            )
        except OSError as exc:
            detail = f"Git rollback error: {exc}"

    log_event(
        db_path=db_path,
        event_type="checkpoint_rollback",
        source="runner.py",
        role="Reviewer",
        model_name=None,
        task_id=task_id,
        payload={
            "checkpoint_id": ckpt_id,
            "git_commit": git_commit,
            "rolled_back": rolled_back,
            "detail": detail,
        },
    )
    return {
        "rolled_back": rolled_back,
        "checkpoint_id": ckpt_id,
        "git_commit": git_commit,
        "detail": detail,
    }


def run_review_loop(
    project_dir: Path,
    task_prompt: str,
    base_url: str | None = None,
    api_key: str | None = None,
    task_id: str | None = None,
    max_fix_cycles: int = 2,
    rollback_on_blocked: bool = False,
) -> str:
    db_path = project_dir / "memory" / "workspace.db"

    for cycle in range(max_fix_cycles + 1):
        tests_ok, test_out = run_pytest(project_dir)
        diff_txt = get_git_diff(project_dir)

        review_prompt = (
            f"Task spec:\n{task_prompt}\n\n"
            f"Deterministic checks passed: {tests_ok}\n"
            "Return APPROVED if everything passes and matches scope, or numbered BLOCKER items."
        )
        verdict, rev_model = run_single_role(
            project_dir=project_dir,
            role="Reviewer",
            task_prompt=review_prompt,
            base_url=base_url,
            api_key=api_key,
            task_id=task_id,
            apply_edits=False,
            diff_text=diff_txt,
            test_output=test_out,
        )

        _clean_verdict = verdict.removeprefix("[reasoning-fallback]").strip().lstrip("*#` ").upper()
        if tests_ok and _clean_verdict.startswith("APPROVED"):
            log_event(
                db_path,
                event_type="review_approved",
                source="runner.py",
                role="Reviewer",
                model_name=rev_model,
                task_id=task_id,
                payload={"cycle": cycle},
            )
            update_handoff(
                project_dir=project_dir,
                objective=task_prompt,
                completed=f"Tests passed and Reviewer approved on cycle {cycle}.",
                reason="Review APPROVED.",
                next_step="Mark task done or pick next task from STATE.md.",
            )
            return "APPROVED"

        if cycle >= max_fix_cycles:
            log_event(
                db_path,
                event_type="review_max_cycles_reached",
                source="runner.py",
                role="Reviewer",
                model_name=rev_model,
                task_id=task_id,
                payload={"cycles": max_fix_cycles, "tests_ok": tests_ok},
            )
            rb_info = rollback_to_latest_checkpoint(project_dir, task_id=task_id) if rollback_on_blocked else None
            update_handoff(
                project_dir=project_dir,
                objective=task_prompt,
                completed=f"Completed {max_fix_cycles} fix cycle(s); review still not APPROVED. rollback={rb_info}",
                reason="Max fix cycles reached.",
                next_step="Inspect latest diff, test output, and Reviewer blockers manually.",
            )
            return "BLOCKED_MAX_CYCLES"

        fix_prompt = (
            f"Fix the issues found during verification/review (cycle {cycle + 1}/{max_fix_cycles}).\n"
            f"Original task:\n{task_prompt}\n\n"
            f"Reviewer feedback:\n{verdict}"
        )
        coder_out, coder_model = run_single_role(
            project_dir=project_dir,
            role="Coder",
            task_prompt=fix_prompt,
            base_url=base_url,
            api_key=api_key,
            task_id=task_id,
            apply_edits=True,
            diff_text=diff_txt,
            test_output=test_out,
        )
        patch_failed = isinstance(coder_out, str) and coder_out.startswith("[patch-error]")
        update_handoff(
            project_dir=project_dir,
            objective=task_prompt,
            completed=(
                f"Patch error on fix cycle {cycle + 1} via {coder_model}."
                if patch_failed
                else f"Applied fix cycle {cycle + 1} via {coder_model}."
            ),
            reason="Patch failed to apply; retrying verification." if patch_failed else "Re-running tests and Reviewer after fixes.",
            next_step="Check SEARCH/REPLACE block format and run pytest/Reviewer pass.",
        )

    return "BLOCKED_MAX_CYCLES"


def main() -> None:
    parser = argparse.ArgumentParser(description="RelayForge task & review runner.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--role", default="Coder", choices=["Architect", "Prompt-Engineer", "Coder", "Reviewer"])
    parser.add_argument("--task", required=True, help="Task description")
    parser.add_argument("--task-id", default=None)
    parser.add_argument("--apply", action="store_true", help="Apply SEARCH/REPLACE or diff output for Coder")
    parser.add_argument("--with-review", action="store_true", help="Run pytest + Reviewer loop (max 2 fix cycles)")
    parser.add_argument("--max-fix-cycles", type=int, default=2)
    parser.add_argument("--rollback-on-blocked", action="store_true", help="Rollback working tree to latest checkpoint on BLOCKED_MAX_CYCLES")
    parser.add_argument("--base-url", default=None, help="Override provider base URL")
    parser.add_argument("--api-key", default=None, help="Override API key")
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()

    if args.role == "Coder" and not args.with_review:
        out, model_used = run_single_role(
            project_dir=project_dir,
            role="Coder",
            task_prompt=args.task,
            base_url=args.base_url,
            api_key=args.api_key,
            task_id=args.task_id,
            apply_edits=args.apply,
        )
        print(f"[Coder @ {model_used}]\n{out}")
        return

    if args.role == "Coder" and args.with_review:
        run_single_role(
            project_dir=project_dir,
            role="Coder",
            task_prompt=args.task,
            base_url=args.base_url,
            api_key=args.api_key,
            task_id=args.task_id,
            apply_edits=args.apply,
        )
        status = run_review_loop(
            project_dir=project_dir,
            task_prompt=args.task,
            base_url=args.base_url,
            api_key=args.api_key,
            task_id=args.task_id,
            max_fix_cycles=args.max_fix_cycles,
            rollback_on_blocked=args.rollback_on_blocked,
        )
        print(f"Review loop status: {status}")
        return

    if args.role == "Reviewer":
        status = run_review_loop(
            project_dir=project_dir,
            task_prompt=args.task,
            base_url=args.base_url,
            api_key=args.api_key,
            task_id=args.task_id,
            max_fix_cycles=args.max_fix_cycles,
            rollback_on_blocked=args.rollback_on_blocked,
        )
        print(f"Review status: {status}")
        return

    out, model_used = run_single_role(
        project_dir=project_dir,
        role=args.role,
        task_prompt=args.task,
        base_url=args.base_url,
        api_key=args.api_key,
        task_id=args.task_id,
        apply_edits=False,
    )
    print(f"[{args.role} @ {model_used}]\n{out}")


if __name__ == "__main__":
    main()