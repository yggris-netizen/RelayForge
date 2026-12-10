from __future__ import annotations

import argparse
import html
import re
import sqlite3
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import yaml

RELAY_ROOT = Path(__file__).resolve().parent.parent

I18N: dict[str, dict[str, str]] = {
    "ru": {
        "title": "RelayForge — Рабочее пространство проекта",
        "switch_lang_btn": "EN",
        "switch_lang_title": "Переключить интерфейс на английский (EN)",
        "project_label": "Проект:",
        "mode_label": "Режим работы:",
        "model_label": "Модель:",
        "model_placeholder": "по умолчанию (из конфига)",
        "role_label": "Роль:",
        "task_label": "Задача или вопрос:",
        "task_placeholder": "Опишите задачу или вопрос для продолжения проекта...",
        "run_role_task": "Запустить роль / задачу",
        "select_model": "Применить модель и режим",
        "save_mode": "Сохранить режим работы",
        "sync_fts": "Обновить память проекта",
        "run_step": "Выполнить следующий шаг",
        "save_exit": "Сохранить итоги и закрыть",
        "preset_label": "Высота окон:",
        "preset_compact": "Компактно",
        "preset_normal": "Стандартно",
        "preset_tall": "Высоко",
        "reset_layout": "Сбросить вид и размеры",
        "font_size_label": "Шрифт:",
        "settings_btn": "Настройки",
        "stream_title": "Поток шагов и ответов",
        "telemetry_title": "Метрики и лимиты памяти",
        "calls": "Вызовов",
        "errors": "Ошибок",
        "tokens": "Токены",
        "recent_events": "Последние события",
        "no_events": "(нет событий)",
        "fts_title": "Поиск по памяти проекта",
        "fts_placeholder": "Найти задачу, решение или заметку в памяти...",
        "search_btn": "Найти в памяти",
        "log_title": "Подсказки и подробный лог",
        "ready": "(готово)",
        "prompt_hint_title": "Правила работы в проекте",
        "prompt_hint_body": (
            "1. Опирайтесь на текущее состояние и передачу контекста проекта.\n"
            "2. Меняйте код точечно (SEARCH/REPLACE или diff), без лишних перезаписей.\n"
            "3. Следите за объёмом заметок состояния, чтобы контекст оставался компактным.\n"
            "4. Тяните мышью за правый нижний угол любой панели или поля, чтобы изменить размер."
        ),
        "state_title": "Текущее состояние (STATE.md)",
        "handoff_title": "Передача контекста (HANDOFF.md)",
        "saved_mode": "Сохранён режим работы {mode} для проекта {project}",
        "session_saved_msg": "Итоги сессии сохранены из рабочего пространства для {project}",
        "empty_task_err": "Введите задачу или вопрос перед запуском роли.",
    },
    "en": {
        "title": "RelayForge — Project Workspace",
        "switch_lang_btn": "RU",
        "switch_lang_title": "Switch interface to Russian (RU)",
        "project_label": "Project:",
        "mode_label": "Routing mode:",
        "model_label": "Model:",
        "model_placeholder": "default (from config)",
        "role_label": "Role:",
        "task_label": "Task or prompt:",
        "task_placeholder": "Describe the task or question to continue the project...",
        "run_role_task": "Run role / task",
        "select_model": "Apply model & mode",
        "save_mode": "Save work mode",
        "sync_fts": "Update project memory",
        "run_step": "Run next step",
        "save_exit": "Save summary & close",
        "preset_label": "Box height:",
        "preset_compact": "Compact",
        "preset_normal": "Normal",
        "preset_tall": "Tall",
        "reset_layout": "Reset layout & sizes",
        "font_size_label": "Font:",
        "settings_btn": "Settings",
        "stream_title": "Steps & responses stream",
        "telemetry_title": "Metrics & memory limits",
        "calls": "Calls",
        "errors": "Errors",
        "tokens": "Tokens",
        "recent_events": "Recent events",
        "no_events": "(no events)",
        "fts_title": "Project memory search",
        "fts_placeholder": "Search tasks, decisions, or notes in memory...",
        "search_btn": "Search memory",
        "log_title": "Guidelines & detailed log",
        "ready": "(ready)",
        "prompt_hint_title": "Project workflow tips",
        "prompt_hint_body": (
            "1. Rely on current project state and handoff notes.\n"
            "2. Prefer targeted edits (SEARCH/REPLACE or diff) over full rewrites.\n"
            "3. Keep state notes concise so context stays focused.\n"
            "4. Drag the bottom-right corner of any card or field to resize."
        ),
        "state_title": "Current state (STATE.md)",
        "handoff_title": "Context handoff (HANDOFF.md)",
        "saved_mode": "Saved work mode {mode} for project {project}",
        "session_saved_msg": "Session summary saved from workspace for {project}",
        "empty_task_err": "Enter a task or prompt before running a role.",
    },
}


def normalize_lang(lang: str | None) -> str:
    val = (lang or "ru").strip().lower()
    return "en" if val == "en" else "ru"


def list_projects(root: Path) -> list[str]:
    proj_dir = root / "projects"
    if not proj_dir.exists():
        return []
    return sorted(
        p.name for p in proj_dir.iterdir()
        if p.is_dir() and not p.name.startswith(".")
    )


def resolve_project_path(root: Path, name: str) -> tuple[Path, bool]:
    projects = list_projects(root)
    if not projects:
        raise FileNotFoundError("No projects found in projects/")
    fallback_used = bool(name) and name not in projects
    chosen = name if name in projects else projects[0]
    return (root / "projects" / chosen).resolve(), fallback_used


def safe_project_path(root: Path, name: str) -> Path:
    proj_path, _ = resolve_project_path(root, name)
    return proj_path


def get_routing_mode(project_dir: Path) -> str:
    cfg_path = project_dir / "project.yaml"
    if not cfg_path.exists():
        return "hybrid"
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    mode = ((data.get("routing") or {}).get("mode") or "hybrid").strip().lower()
    return mode if mode in ("hybrid", "local-first", "cloud-first") else "hybrid"


def set_routing_mode(project_dir: Path, mode: str) -> None:
    if mode not in ("hybrid", "local-first", "cloud-first"):
        raise ValueError(f"Unsupported routing mode: {mode}")
    cfg_path = project_dir / "project.yaml"
    raw = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
    data = yaml.safe_load(raw) or {}
    if not isinstance(data, dict):
        data = {}
    routing = data.get("routing")
    if not isinstance(routing, dict):
        routing = {}
        data["routing"] = routing
    routing["mode"] = mode

    lines = raw.splitlines()
    in_routing = False
    routing_indent = -1
    replaced = False
    out_lines: list[str] = []
    for line in lines:
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if not in_routing:
            if stripped.startswith("routing:"):
                in_routing = True
                routing_indent = indent
            out_lines.append(line)
            continue
        if stripped and not stripped.startswith("#") and indent <= routing_indent:
            if not replaced:
                child_pad = " " * (routing_indent + 2)
                out_lines.append(f'{child_pad}mode: "{mode}"')
                replaced = True
            in_routing = False
            if stripped.startswith("routing:"):
                in_routing = True
                routing_indent = indent
            out_lines.append(line)
            continue
        if not replaced and re.match(r"^mode\s*:", stripped):
            pad = " " * indent
            out_lines.append(f'{pad}mode: "{mode}"')
            replaced = True
        else:
            out_lines.append(line)

    if in_routing and not replaced:
        child_pad = " " * (routing_indent + 2)
        out_lines.append(f'{child_pad}mode: "{mode}"')
        replaced = True

    if replaced:
        trailing = "\n" if raw.endswith("\n") or not raw else ""
        updated = "\n".join(out_lines) + trailing
    else:
        updated = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    cfg_path.write_text(updated, encoding="utf-8")



def read_text_safe(path: Path, max_chars: int = 8000) -> str:
    if not path.exists():
        return "(missing)"
    txt = path.read_text(encoding="utf-8", errors="replace")
    return txt[-max_chars:] if len(txt) > max_chars else txt


def query_workspace_stats(project_dir: Path, fts_query: str = "", no_events_label: str = "(no events)") -> dict[str, object]:
    db_path = project_dir / "memory" / "workspace.db"
    stats: dict[str, object] = {
        "calls": 0,
        "errors": 0,
        "in_tokens": 0,
        "out_tokens": 0,
        "recent_events": [],
        "fts_hits": [],
        "no_events_label": no_events_label,
    }
    if not db_path.exists():
        return stats

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS calls,
                COALESCE(SUM(CASE WHEN error_type IS NOT NULL AND error_type != '' OR status_code >= 400 THEN 1 ELSE 0 END), 0) AS errors,
                COALESCE(SUM(prompt_tokens), 0) AS in_tokens,
                COALESCE(SUM(completion_tokens), 0) AS out_tokens
            FROM usage_log
            """
        ).fetchone()
        if row:
            stats["calls"] = int(row["calls"])
            stats["errors"] = int(row["errors"])
            stats["in_tokens"] = int(row["in_tokens"])
            stats["out_tokens"] = int(row["out_tokens"])

        ev_rows = conn.execute(
            "SELECT event_type, source, role, model_name, created_at FROM events ORDER BY id DESC LIMIT 10"
        ).fetchall()
        stats["recent_events"] = [dict(r) for r in ev_rows]

        if fts_query.strip():
            safe_q = '"' + fts_query.replace('"', '""').strip() + '"'
            try:
                hits = conn.execute(
                    "SELECT doc_type, ref_id, title, snippet(memory_fts, 3, '[', ']', '...', 12) AS snip FROM memory_fts WHERE memory_fts MATCH ? LIMIT 8",
                    (safe_q,),
                ).fetchall()
                stats["fts_hits"] = [dict(h) for h in hits]
            except sqlite3.OperationalError:
                stats["fts_hits"] = []
    return stats


def run_cli_script(script_name: str, args: list[str]) -> str:
    cmd = [sys.executable, str(RELAY_ROOT / "core" / script_name), *args]
    res = subprocess.run(
        cmd,
        cwd=str(RELAY_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    out = (res.stdout or "") + ("\n" + res.stderr if res.stderr else "")
    return out.strip() or f"(exit code {res.returncode})"


def render_page(
    root: Path,
    project_name: str,
    fts_query: str = "",
    action_log: str = "",
    lang: str = "ru",
    selected_model: str = "",
    selected_role: str = "Coder",
    task_text: str = "",
) -> str:
    cur_lang = normalize_lang(lang)
    next_lang = "en" if cur_lang == "ru" else "ru"
    t = I18N[cur_lang]

    projects = list_projects(root)
    proj_dir, fallback_used = resolve_project_path(root, project_name)
    active_proj = proj_dir.name
    if fallback_used and not action_log:
        action_log = f"Fallback project '{project_name}' -> '{active_proj}'"
    mode = get_routing_mode(proj_dir)
    guard_out = run_cli_script("memory_guard.py", [str(proj_dir)])
    stats = query_workspace_stats(proj_dir, fts_query=fts_query, no_events_label=t["no_events"])
    state_txt = read_text_safe(proj_dir / "memory" / "STATE.md", 5000)
    handoff_txt = read_text_safe(proj_dir / "memory" / "HANDOFF.md", 5000)

    switch_url = f"/?project={quote(active_proj)}&lang={next_lang}"
    if fts_query.strip():
        switch_url += f"&q={quote(fts_query.strip())}"

    options_html = "\n".join(
        f'<option value="{html.escape(p)}" {"selected" if p == active_proj else ""}>{html.escape(p)}</option>'
        for p in projects
    )
    mode_options = "\n".join(
        f'<option value="{m}" {"selected" if m == mode else ""}>{m}</option>'
        for m in ("hybrid", "local-first", "cloud-first")
    )
    role_options = "\n".join(
        f'<option value="{r}" {"selected" if r == selected_role else ""}>{r}</option>'
        for r in ("Architect", "Prompt-Engineer", "Coder", "Reviewer")
    )

    events_html = "\n".join(
        f"<li><code>{html.escape(str(e['created_at'])[:19])}</code> "
        f"<b>{html.escape(str(e['event_type']))}</b> "
        f"[{html.escape(str(e.get('role') or '-'))} / {html.escape(str(e.get('model_name') or '-'))}]</li>"
        for e in (stats["recent_events"] or [])  # type: ignore[union-attr]
    ) or f"<li>{html.escape(t['no_events'])}</li>"

    fts_html = "\n".join(
        f"<li><b>{html.escape(str(h['doc_type']))}:{html.escape(str(h['ref_id']))}</b> — "
        f"{html.escape(str(h['title']))}: <code>{html.escape(str(h['snip']))}</code></li>"
        for h in (stats["fts_hits"] or [])  # type: ignore[union-attr]
    )

    combined_log = (
        f"{t['prompt_hint_title']}:\n{t['prompt_hint_body']}\n\n"
        f"--- Log ---\n{action_log or t['ready']}"
    )

    return f"""<!doctype html>
<html lang="{cur_lang}">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(t["title"])}</title>
  <style>
    :root {{ --ui-font: 14px; }}
    * {{ box-sizing: border-box; }}
    body {{ font-family: Segoe UI, Arial, sans-serif; font-size: var(--ui-font); margin: 16px; background: #111418; color: #e6edf3; overflow-x: hidden; }}
    .topbar {{ position: relative; display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; }}
    .topbar h1 {{ margin: 0; font-size: 1.15em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .topbar-actions {{ display: inline-flex; align-items: center; gap: 8px; flex-shrink: 0; }}
    .lang-btn {{ display: inline-block; background: #1f6feb; color: #ffffff; border: 1px solid #388bfd; border-radius: 6px; padding: 5px 12px; text-decoration: none; font-weight: 700; white-space: nowrap; }}
    .settings-btn {{ position: relative; z-index: 300; pointer-events: auto; opacity: 1; display: inline-block; background: #1f6feb; color: #ffffff; border: 1px solid #388bfd; border-radius: 6px; padding: 5px 12px; font-weight: 700; cursor: pointer; white-space: nowrap; }}
    .settings-panel {{ display: none; position: absolute; right: 0; top: 40px; z-index: 50; background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 12px; box-shadow: 0 8px 24px rgba(0,0,0,0.45); min-width: 280px; }}
    .settings-panel.open {{ display: flex; flex-direction: column; gap: 10px; }}
    .settings-row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }}
    .toolbar-form {{ display: flex; gap: 8px; flex-wrap: nowrap; align-items: center; overflow-x: auto; padding-bottom: 2px; }}
    .toolbar-form label, .toolbar-form button, .toolbar-form span {{ white-space: nowrap; font-size: 0.92em; }}
    .three-row {{ display: grid; grid-template-columns: repeat(3, minmax(260px, 1fr)); gap: 14px; margin-bottom: 14px; align-items: start; }}
    .two-row {{ display: grid; grid-template-columns: repeat(2, minmax(280px, 1fr)); gap: 14px; margin-bottom: 14px; align-items: start; }}
    .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 12px; min-width: 220px; min-height: 120px; resize: both; overflow-y: auto; overflow-x: hidden; }}
    .center-col {{ display: flex; flex-direction: column; align-items: center; }}
    .role-bar {{ width: 100%; display: flex; justify-content: flex-start; align-items: center; gap: 8px; margin-bottom: 8px; }}
    .center-stack {{ width: 100%; display: flex; flex-direction: column; align-items: center; gap: 8px; }}
    .center-stack > h2, .center-stack > .resizable-box, .center-stack > .resizable-textarea, .center-stack > button {{ width: 100%; }}
    h1, h2 {{ margin: 0 0 8px 0; font-size: 1.05em; }}
    select, input, textarea, button {{ background: #0d1117; color: #e6edf3; border: 1px solid #30363d; border-radius: 6px; padding: 5px 9px; font-size: inherit; }}
    input.resizable-input {{ resize: both; overflow-y: auto; overflow-x: hidden; min-width: 160px; min-height: 32px; max-width: 100%; }}
    textarea.resizable-textarea {{ resize: both; overflow-y: auto; overflow-x: hidden; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; width: 100%; min-width: 200px; min-height: 54px; max-width: 100%; }}
    button {{ background: #238636; border-color: #2ea043; cursor: pointer; font-weight: 600; }}
    button.secondary-btn {{ background: #21262d; border-color: #30363d; font-weight: 500; padding: 4px 8px; }}
    .preset-group {{ display: inline-flex; align-items: center; gap: 4px; flex-wrap: nowrap; }}
    pre.resizable-box {{ background: #0d1117; padding: 8px 10px; border: 1px solid #30363d; border-radius: 6px; overflow-y: auto; overflow-x: hidden; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; width: 100%; min-width: 180px; min-height: 80px; resize: both; font-size: 0.88em; margin: 0 0 8px 0; }}
    .list-box {{ background: #0d1117; padding: 8px 12px 8px 24px; border: 1px solid #30363d; border-radius: 6px; overflow-y: auto; overflow-x: hidden; overflow-wrap: anywhere; word-break: break-word; width: 100%; min-width: 180px; min-height: 80px; resize: both; margin: 0 0 8px 0; }}
    .kpi {{ display: flex; gap: 12px; font-size: 0.92em; margin-bottom: 8px; flex-wrap: wrap; }}
  
    #card-metrics {{ overflow: visible; }}
    #list-fts, #textarea-task, #box-stream, #list-events {{ overflow-y: auto; overflow-x: hidden; overflow-wrap: anywhere; word-break: break-word; resize: both; }}

    .settings-btn {{ position: relative; z-index: 200; pointer-events: auto; opacity: 1; display: inline-flex; align-items: center; gap: 6px; background: #1f6feb; color: #ffffff; border: 1px solid #388bfd; border-radius: 6px; padding: 5px 12px; font-weight: 700; cursor: pointer; white-space: nowrap; }}
    .settings-btn:hover {{ background: #388bfd; }}
    .settings-panel.open {{ display: flex !important; flex-direction: column; gap: 10px; z-index: 210; }}
    #list-fts, #textarea-task, #box-stream, #list-events {{ overflow-y: auto !important; overflow-x: hidden !important; overflow-wrap: anywhere; word-break: break-word; resize: both; }}

    html, body {{ font-size: var(--ui-font, 14px); }}
    #list-fts {{ height: 120px; overflow-y: scroll !important; overflow-x: hidden !important; overflow-wrap: anywhere; word-break: break-word; resize: both; }}
    #textarea-task {{ height: 78px; overflow-y: scroll !important; overflow-x: hidden !important; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; resize: both; }}
    #box-stream {{ height: 210px; overflow-y: scroll !important; overflow-x: hidden !important; white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word; resize: both; }}
    #list-events {{ height: 240px; overflow-y: scroll !important; overflow-x: hidden !important; overflow-wrap: anywhere; word-break: break-word; resize: both; }}
</style>
</head>
<body>
  <div class="topbar">
    <h1>{html.escape(t["title"])} — <code>{html.escape(active_proj)}</code></h1>
    <div class="topbar-actions">
      <button type="button" class="settings-btn" id="btn-toggle-settings" aria-expanded="false">{html.escape(t["settings_btn"])}</button>
      <a class="lang-btn" href="{html.escape(switch_url)}" title="{html.escape(t["switch_lang_title"])}">{html.escape(t["switch_lang_btn"])}</a>
    </div>
    <div class="settings-panel" id="settings-panel">
      <div class="settings-row">
        <span>{html.escape(t["preset_label"])}</span>
        <div class="preset-group">
          <button type="button" class="secondary-btn" data-preset="compact">{html.escape(t["preset_compact"])}</button>
          <button type="button" class="secondary-btn" data-preset="normal">{html.escape(t["preset_normal"])}</button>
          <button type="button" class="secondary-btn" data-preset="tall">{html.escape(t["preset_tall"])}</button>
        </div>
      </div>
      <div class="settings-row">
        <span>{html.escape(t["font_size_label"])}</span>
        <div class="preset-group">
          <button type="button" class="secondary-btn" data-font="12px">A-</button>
          <button type="button" class="secondary-btn" data-font="14px">A</button>
          <button type="button" class="secondary-btn" data-font="16px">A+</button>
        </div>
      </div>
      <div class="settings-row">
        <button type="button" class="secondary-btn" id="btn-reset-layout" style="width:100%;">{html.escape(t["reset_layout"])}</button>
      </div>
    </div>
  </div>

  <div class="card" id="card-controls" style="margin-bottom:14px;">
    <form method="POST" action="/action" class="toolbar-form">
      <input type="hidden" name="lang" value="{html.escape(cur_lang)}" />
      <label>{html.escape(t["project_label"])} <select name="project">{options_html}</select></label>
      <label>{html.escape(t["mode_label"])} <select name="mode">{mode_options}</select></label>
      <label>{html.escape(t["model_label"])} <input class="resizable-input" id="input-model" type="text" name="model" value="{html.escape(selected_model)}" placeholder="{html.escape(t["model_placeholder"])}" /></label>
      <button type="submit" name="op" value="select_model">{html.escape(t["select_model"])}</button>
      <button type="submit" name="op" value="save_mode">{html.escape(t["save_mode"])}</button>
      <button type="submit" name="op" value="sync_fts">{html.escape(t["sync_fts"])}</button>
      <button type="submit" name="op" value="run_step">{html.escape(t["run_step"])}</button>
      <button type="submit" name="op" value="save_exit">{html.escape(t["save_exit"])}</button>
    </form>
  </div>

  <div class="three-row">
    <div class="card" id="card-metrics">
      <h2>{html.escape(t["telemetry_title"])}</h2>
      <div class="kpi">
        <span>{html.escape(t["calls"])}: <b>{stats["calls"]}</b></span>
        <span>{html.escape(t["errors"])}: <b>{stats["errors"]}</b></span>
        <span>{html.escape(t["tokens"])}: <b>{int(stats["in_tokens"]) + int(stats["out_tokens"])}</b> (in={stats["in_tokens"]}, out={stats["out_tokens"]})</span>
      </div>
      <pre class="resizable-box" id="box-guard" style="height:120px;">{html.escape(guard_out)}</pre>
      <h2>{html.escape(t["fts_title"])}</h2>
      <form method="GET" action="/" style="display:flex; gap:6px; margin-bottom:8px; flex-wrap:wrap; align-items:center;">
        <input type="hidden" name="project" value="{html.escape(active_proj)}" />
        <input type="hidden" name="lang" value="{html.escape(cur_lang)}" />
        <input class="resizable-input" id="input-fts" type="text" name="q" value="{html.escape(fts_query)}" placeholder="{html.escape(t["fts_placeholder"])}" />
        <button type="submit">{html.escape(t["search_btn"])}</button>
      </form>
      <ul class="list-box" id="list-fts" style="height:120px;">{fts_html}</ul>
    </div>

    <div class="card center-col" id="card-chat-stream">
      <form method="POST" action="/action" class="center-stack">
        <input type="hidden" name="lang" value="{html.escape(cur_lang)}" />
        <input type="hidden" name="project" value="{html.escape(active_proj)}" />
        <input type="hidden" name="mode" value="{html.escape(mode)}" />
        <input type="hidden" name="model" value="{html.escape(selected_model)}" />
        <div class="role-bar">
          <label>{html.escape(t["role_label"])} <select name="role">{role_options}</select></label>
        </div>
        <h2>{html.escape(t["task_placeholder"])}</h2>
        <textarea class="resizable-textarea" id="textarea-task" name="task" rows="3" placeholder="{html.escape(t["task_placeholder"])}" style="height:78px;">{html.escape(task_text)}</textarea>
        <button type="submit" name="op" value="run_role_task">{html.escape(t["run_role_task"])}</button>
      </form>

      <div class="center-stack" style="margin-top:10px;">
        <h2>{html.escape(t["stream_title"])}</h2>
        <pre class="resizable-box" id="box-stream" style="height:210px;">{html.escape(action_log or t["ready"])}</pre>
        <h2>{html.escape(t["log_title"])}</h2>
        <pre class="resizable-box" id="box-log" style="height:140px;">{html.escape(combined_log)}</pre>
      </div>
    </div>

    <div class="card" id="card-events">
      <h2>{html.escape(t["recent_events"])}</h2>
      <ul class="list-box" id="list-events" style="height:340px;">{events_html}</ul>
    </div>
  </div>

  <div class="two-row">
    <div class="card" id="card-state">
      <h2>{html.escape(t["state_title"])}</h2>
      <pre class="resizable-box" id="box-state" style="height:220px;">{html.escape(state_txt)}</pre>
    </div>
    <div class="card" id="card-handoff">
      <h2>{html.escape(t["handoff_title"])}</h2>
      <pre class="resizable-box" id="box-handoff" style="height:220px;">{html.escape(handoff_txt)}</pre>
    </div>
  </div>

  <script><script>
    (function () {{
      const STORAGE_KEY = "relayforge_sizes_v1";
      let isResetting = false;
      let saved = {{}};
      try {{ saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{{}}"); }} catch (e) {{ saved = {{}}; }}

      const targets = Array.from(document.querySelectorAll(".card, .resizable-box, .resizable-textarea, .list-box, .resizable-input"));
      const initialStyles = new Map();

      const presets = {{
        compact: {{ stream: "150px", log: "100px", guard: "85px", state: "150px", handoff: "150px", task: "52px", events: "220px" }},
        normal:  {{ stream: "210px", log: "140px", guard: "120px", state: "220px", handoff: "220px", task: "78px", events: "340px" }},
        tall:    {{ stream: "340px", log: "220px", guard: "170px", state: "340px", handoff: "340px", task: "120px", events: "480px" }}
      }};

      const boxPresetMap = {{
        "box-stream": "stream",
        "box-log": "log",
        "box-guard": "guard",
        "box-state": "state",
        "box-handoff": "handoff",
        "textarea-task": "task",
        "list-events": "events"
      }};

      function applyFont(sizePx) {{
        if (!sizePx) return;
        document.documentElement.style.setProperty("--ui-font", sizePx);
      }}

      function persistAll() {{
        if (isResetting) return;
        const next = {{ _font: document.documentElement.style.getPropertyValue("--ui-font") || "" }};
        targets.forEach((el, idx) => {{
          const key = el.id || ("el_" + idx);
          if (el.style.width || el.style.height) {{
            next[key] = {{ w: el.style.width || "", h: el.style.height || "" }};
          }}
        }});
        saved = next;
        try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(saved)); }} catch (e) {{}}
      }}

      if (saved && saved._font) {{
        applyFont(saved._font);
      }}

      targets.forEach((el, idx) => {{
        const key = el.id || ("el_" + idx);
        initialStyles.set(el, {{
          width: el.style.width || "",
          height: el.style.height || ""
        }});
        if (saved[key]) {{
          if (saved[key].w) el.style.width = saved[key].w;
          if (saved[key].h) el.style.height = saved[key].h;
        }}
        el.addEventListener("pointerup", () => {{ if (!isResetting) persistAll(); }});
        el.addEventListener("mouseup", () => {{ if (!isResetting) persistAll(); }});
      }});

      document.querySelectorAll("[data-preset]").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          const p = presets[btn.getAttribute("data-preset")];
          if (!p) return;
          Object.entries(boxPresetMap).forEach(([id, slot]) => {{
            const el = document.getElementById(id);
            if (el && p[slot]) el.style.height = p[slot];
          }});
          persistAll();
        }});
      }});

      document.querySelectorAll("[data-font]").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          applyFont(btn.getAttribute("data-font"));
          persistAll();
        }});
      }});

      const toggleSettingsBtn = document.getElementById("btn-toggle-settings");
      const settingsPanel = document.getElementById("settings-panel");
      if (toggleSettingsBtn && settingsPanel) {{
        toggleSettingsBtn.disabled = false;
        toggleSettingsBtn.addEventListener("click", (ev) => {{
          ev.preventDefault();
          ev.stopPropagation();
          const willOpen = !settingsPanel.classList.contains("open");
          settingsPanel.classList.toggle("open", willOpen);
          toggleSettingsBtn.setAttribute("aria-expanded", willOpen ? "true" : "false");
        }});
        document.addEventListener("click", (ev) => {{
          if (!settingsPanel.contains(ev.target) && !toggleSettingsBtn.contains(ev.target)) {{
            settingsPanel.classList.remove("open");
            toggleSettingsBtn.setAttribute("aria-expanded", "false");
          }}
        }});
      }}

      const resetBtn = document.getElementById("btn-reset-layout");
      if (resetBtn) {{
        resetBtn.addEventListener("click", () => {{
          isResetting = true;
          try {{ localStorage.removeItem(STORAGE_KEY); }} catch (e) {{}}
          saved = {{}};
          document.documentElement.style.removeProperty("--ui-font");
          targets.forEach((el) => {{
            const init = initialStyles.get(el);
            if (init) {{
              el.style.width = init.width;
              el.style.height = init.height;
            }} else {{
              el.style.width = "";
              el.style.height = "";
            }}
          }});
          setTimeout(() => {{ isResetting = false; }}, 180);
        }});
      }}
    }})();
  </script>
  <script id="rf-settings-toggle-script">
    (function () {{
      var SIZE_KEY = "relayforge_sizes_v1";
      var FONT_KEY = "relayforge_font_v1";
      var presets = {{
        compact: {{ "box-stream": "140px", "textarea-task": "56px", "list-fts": "95px", "list-events": "160px", "box-log": "100px", "box-guard": "85px", "box-state": "150px", "box-handoff": "150px" }},
        normal:  {{ "box-stream": "210px", "textarea-task": "78px", "list-fts": "120px", "list-events": "240px", "box-log": "140px", "box-guard": "120px", "box-state": "220px", "box-handoff": "220px" }},
        tall:    {{ "box-stream": "360px", "textarea-task": "120px", "list-fts": "180px", "list-events": "360px", "box-log": "220px", "box-guard": "160px", "box-state": "340px", "box-handoff": "340px" }}
      }};

      function applyFont(sz) {{
        if (!sz) return;
        document.documentElement.style.setProperty("--ui-font", sz);
        document.body.style.fontSize = sz;
        try {{ localStorage.setItem(FONT_KEY, sz); }} catch (e) {{}}
      }}

      function saveBoxHeights() {{
        var saved = {{}};
        try {{ saved = JSON.parse(localStorage.getItem(SIZE_KEY) || "{{}}"); }} catch (e) {{ saved = {{}}; }}
        Object.keys(presets.normal).forEach(function (id) {{
          var el = document.getElementById(id);
          if (el) {{
            saved[id] = {{
              w: el.style.width || saved[id]?.w || "",
              h: el.style.height || ""
            }};
          }}
        }});
        try {{ localStorage.setItem(SIZE_KEY, JSON.stringify(saved)); }} catch (e) {{}}
      }}

      function applyPreset(name) {{
        var p = presets[name];
        if (!p) return;
        Object.keys(p).forEach(function (id) {{
          var el = document.getElementById(id);
          if (el) {{
            el.style.height = p[id];
          }}
        }});
        saveBoxHeights();
      }}

      function resetLayout() {{
        try {{
          localStorage.removeItem(SIZE_KEY);
          localStorage.removeItem(FONT_KEY);
        }} catch (e) {{}}
        applyFont("14px");
        Object.keys(presets.normal).forEach(function (id) {{
          var el = document.getElementById(id);
          if (el) {{
            el.style.width = "";
            el.style.height = presets.normal[id];
          }}
        }});
      }}

      function initControls() {{
        var btn = document.getElementById("btn-toggle-settings");
        var panel = document.getElementById("settings-panel");
        if (btn && panel && btn.dataset.rfBound !== "1") {{
          btn.dataset.rfBound = "1";
          btn.disabled = false;
          btn.removeAttribute("disabled");
          btn.addEventListener("click", function (ev) {{
            ev.preventDefault();
            ev.stopPropagation();
            var isOpen = panel.classList.contains("open") || panel.style.display === "flex";
            var nextOpen = !isOpen;
            panel.classList.toggle("open", nextOpen);
            panel.style.display = nextOpen ? "flex" : "none";
            btn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
          }}, true);
          document.addEventListener("click", function (ev) {{
            if (!panel.contains(ev.target) && !btn.contains(ev.target)) {{
              panel.classList.remove("open");
              panel.style.display = "none";
              btn.setAttribute("aria-expanded", "false");
            }}
          }});
        }}

        document.querySelectorAll("[data-preset]").forEach(function (b) {{
          if (b.dataset.rfPresetBound === "1") return;
          b.dataset.rfPresetBound = "1";
          b.addEventListener("click", function (ev) {{
            ev.preventDefault();
            ev.stopPropagation();
            applyPreset(b.getAttribute("data-preset"));
          }});
        }});

        document.querySelectorAll("[data-font]").forEach(function (b) {{
          if (b.dataset.rfFontBound === "1") return;
          b.dataset.rfFontBound = "1";
          b.addEventListener("click", function (ev) {{
            ev.preventDefault();
            ev.stopPropagation();
            applyFont(b.getAttribute("data-font"));
          }});
        }});

        var resetBtn = document.getElementById("btn-reset-layout");
        if (resetBtn && resetBtn.dataset.rfResetBound !== "1") {{
          resetBtn.dataset.rfResetBound = "1";
          resetBtn.addEventListener("click", function (ev) {{
            ev.preventDefault();
            ev.stopPropagation();
            resetLayout();
          }});
        }}

        try {{
          var savedFont = localStorage.getItem(FONT_KEY);
          if (savedFont) applyFont(savedFont);
        }} catch (e) {{}}
      }}

      if (document.readyState === "loading") {{
        document.addEventListener("DOMContentLoaded", initControls);
      }} else {{
        initControls();
      }}
    }})();
  </script>
</body>
</html>"""


def make_handler(root: Path):
    class DashboardHandler(BaseHTTPRequestHandler):
        def _send_html(self, body: str, status: int = 200) -> None:
            raw = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            proj = (qs.get("project") or [""])[0]
            q = (qs.get("q") or [""])[0]
            lang = normalize_lang((qs.get("lang") or ["ru"])[0])
            try:
                html_doc = render_page(root, proj, fts_query=q, lang=lang)
                self._send_html(html_doc, 200)
            except Exception as exc:
                self._send_html(f"<pre>{html.escape(str(exc))}</pre>", 500)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            form = parse_qs(raw)
            proj = (form.get("project") or [""])[0]
            mode = (form.get("mode") or ["hybrid"])[0]
            model_name = (form.get("model") or [""])[0].strip()
            role_name = (form.get("role") or ["Coder"])[0].strip()
            if role_name not in ("Architect", "Prompt-Engineer", "Coder", "Reviewer"):
                role_name = "Coder"
            task_val = (form.get("task") or [""])[0].strip()
            op = (form.get("op") or [""])[0]
            lang = normalize_lang((form.get("lang") or ["ru"])[0])
            t = I18N[lang]
            log_text = ""
            try:
                proj_dir = safe_project_path(root, proj)
                if op == "select_model":
                    set_routing_mode(proj_dir, mode)
                    log_text = f"Project={proj_dir.name}, mode={mode}, model={model_name or 'default'}"
                elif op == "save_mode":
                    set_routing_mode(proj_dir, mode)
                    log_text = t["saved_mode"].format(mode=mode, project=proj_dir.name)
                elif op == "sync_fts":
                    log_text = run_cli_script("task_loop.py", [str(proj_dir), "--sync-only"])
                elif op == "run_step":
                    step_args = [str(proj_dir), "--mode", mode, "--rollback-on-blocked"]
                    if model_name:
                        step_args.extend(["--model", model_name])
                    log_text = run_cli_script("task_loop.py", step_args)
                elif op == "run_role_task":
                    if not task_val:
                        log_text = t["empty_task_err"]
                    else:
                        runner_args = [str(proj_dir), "--role", role_name, "--task", task_val, "--rollback-on-blocked"]
                        log_text = run_cli_script("runner.py", runner_args)
                elif op == "save_exit":
                    log_text = run_cli_script(
                        "session_exit.py",
                        [
                            str(proj_dir),
                            "--summary",
                            t["session_saved_msg"].format(project=proj_dir.name),
                            "--stop-dashboard",
                            "--port",
                            "8765",
                        ],
                    )
                html_doc = render_page(
                    root,
                    proj_dir.name,
                    action_log=log_text,
                    lang=lang,
                    selected_model=model_name,
                    selected_role=role_name,
                    task_text=task_val,
                )
                self._send_html(html_doc, 200)
            except Exception as exc:
                html_doc = render_page(
                    root,
                    proj,
                    action_log=f"ERROR: {exc}",
                    lang=lang,
                    selected_model=model_name,
                    selected_role=role_name,
                    task_text=task_val,
                )
                self._send_html(html_doc, 200)

        def log_message(self, format: str, *args: object) -> None:
            return

    return DashboardHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="RelayForge local web control dashboard.")
    parser.add_argument("--root", type=Path, default=RELAY_ROOT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.root))
    print(f"RelayForge Dashboard running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()