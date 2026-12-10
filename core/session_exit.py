from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

RELAY_ROOT = Path(__file__).resolve().parent.parent


def update_handoff(project_dir: Path, summary: str, next_step: str, reason: str) -> None:
    handoff_path = project_dir / "memory" / "HANDOFF.md"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    content = (
        f"# Передача контекста: {project_dir.name}\n"
        f"Время: {now}\n\n"
        f"## Итоги сессии\n"
        f"- {summary}\n\n"
        f"## Причина переключения / выхода\n"
        f"- {reason}\n\n"
        f"## Следующий шаг\n"
        f"- {next_step}\n"
    )
    handoff_path.write_text(content, encoding="utf-8")


def update_state_timestamp_and_note(project_dir: Path, note: str) -> None:
    state_path = project_dir / "memory" / "STATE.md"
    if not state_path.exists():
        return
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = state_path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    for line in lines:
        if line.startswith("Updated:") or line.startswith("Обновлено:"):
            out.append(f"Обновлено: {today}")
        else:
            out.append(line)
    trimmed = out[:50]
    if note.strip() and len(trimmed) < 50:
        last_line = f"- Заметка последней сессии: {note.strip()[:120]}"
        if not any(l.startswith(("- Last session note:", "- Заметка последней сессии:")) for l in trimmed):
            trimmed.append(last_line)
        else:
            trimmed = [
                last_line if l.startswith(("- Last session note:", "- Заметка последней сессии:")) else l
                for l in trimmed
            ]
    state_path.write_text("\n".join(trimmed[:50]) + "\n", encoding="utf-8")


def record_session_db(project_dir: Path, summary: str, next_step: str) -> str:
    db_path = project_dir / "memory" / "workspace.db"
    if not db_path.exists():
        return "(нет workspace.db)"
    now = datetime.now(timezone.utc).isoformat()
    ckpt_id = f"CKPT-SESSION-{int(datetime.now(timezone.utc).timestamp())}"
    payload = json.dumps(
        {"summary": summary, "next_step": next_step, "project": project_dir.name},
        ensure_ascii=False,
    )
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO checkpoints(id, task_id, git_commit, git_worktree, role, model_name, summary, created_at)
            VALUES (?, NULL, NULL, NULL, 'SessionExit', 'local-workspace', ?, ?)
            """,
            (ckpt_id, summary, now),
        )
        conn.execute(
            """
            INSERT INTO events(task_id, event_type, source, role, model_name, payload_json, created_at)
            VALUES (NULL, 'session_closed', 'session_exit.py', 'SessionExit', NULL, ?, ?)
            """,
            (payload, now),
        )
        conn.commit()
    return ckpt_id


def run_core_step(script_name: str, args: list[str]) -> str:
    res = subprocess.run(
        [sys.executable, str(RELAY_ROOT / "core" / script_name), *args],
        cwd=str(RELAY_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    return ((res.stdout or "") + ("\n" + res.stderr if res.stderr else "")).strip()


def stop_dashboard_port(port: int) -> str:
    if sys.platform != "win32":
        return "(остановка порта пропущена)"
    ps_cmd = (
        f"$conns = Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue; "
        "if ($conns) { "
        "  $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique; "
        "  foreach ($pid in $pids) { Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue }; "
        "  Write-Output ('Остановлены процессы панели (PID): ' + ($pids -join ', ')) "
        "} else { Write-Output 'Нет активного процесса на порту ' + " + str(port) + " }"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, check=False)
    return (res.stdout or res.stderr or "").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Сохранить итоги сессии в память RelayForge и выйти.")
    parser.add_argument("project_dir", type=Path, help="Путь к projects/<name>")
    parser.add_argument("--summary", default="Сессия завершена; состояние рабочего пространства сохранено.", help="Итоги сессии")
    parser.add_argument("--next-step", default="Продолжить работу по memory/HANDOFF.md и memory/STATE.md.", help="Следующий шаг")
    parser.add_argument("--reason", default="Ручной выход из сессии", help="Причина завершения сессии")
    parser.add_argument("--stop-dashboard", action="store_true", help="Остановить запущенный сервер панели управления")
    parser.add_argument("--port", type=int, default=8765, help="Порт панели управления")
    args = parser.parse_args()

    proj = args.project_dir.resolve()
    if not proj.exists():
        raise FileNotFoundError(f"Проект не найден: {proj}")

    update_handoff(proj, args.summary, args.next_step, args.reason)
    update_state_timestamp_and_note(proj, args.summary)
    ckpt_id = record_session_db(proj, args.summary, args.next_step)
    sync_out = run_core_step("task_loop.py", [str(proj), "--sync-only"])
    guard_out = run_core_step("memory_guard.py", [str(proj)])

    print(f"Чекпоинт сохранён: {ckpt_id}")
    if sync_out:
        print(sync_out)
    if guard_out:
        print(guard_out)

    if args.stop_dashboard:
        print(stop_dashboard_port(args.port))


if __name__ == "__main__":
    main()