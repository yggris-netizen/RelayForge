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
        "title": "RelayForge — Панель управления",
        "switch_lang_btn": "EN",
        "switch_lang_title": "Переключить интерфейс на английский (EN)",
        "project_label": "Проект:",
        "mode_label": "Режим маршрутизации:",
        "save_mode": "Сохранить режим",
        "sync_fts": "Синхронизировать FTS5",
        "run_step": "Запустить шаг task_loop",
        "save_exit": "Зафиксировать сессию и выйти",
        "telemetry_title": "Телеметрия и Memory Guard",
        "calls": "Вызовов",
        "errors": "Ошибок",
        "tokens": "Токены",
        "recent_events": "Последние события",
        "no_events": "(нет событий)",
        "fts_title": "Поиск по памяти (FTS5)",
        "fts_placeholder": "Запрос в workspace.db (промты, задачи, решения)...",
        "search_btn": "Найти",
        "log_title": "Промты, инструкции и лог действий",
        "ready": "(готово)",
        "prompt_hint_title": "Системные инструкции и промты (RU)",
        "prompt_hint_body": (
            "1. Работайте по принципу Stateless LLM: опирайтесь на memory/STATE.md, memory/HANDOFF.md и memory/DECISIONS.md.\n"
            "2. Экономьте токены: запрашивайте и выдавайте изменения через SEARCH/REPLACE или unified diff.\n"
            "3. Соблюдайте лимиты: STATE.md <= 50 строк, AGENTS.md <= 100 строк.\n"
            "4. Тяните мышью за правый нижний угол любого поля ввода/вывода или карточки, чтобы изменить размер по горизонтали и вертикали."
        ),
        "state_title": "memory/STATE.md (текущее состояние)",
        "handoff_title": "memory/HANDOFF.md (передача контекста)",
        "saved_mode": "Сохранён режим маршрутизации {mode} для проекта {project}",
        "session_saved_msg": "Сессия сохранена из панели управления для {project}",
    },
    "en": {
        "title": "RelayForge — Workspace Control",
        "switch_lang_btn": "RU",
        "switch_lang_title": "Switch interface to Russian (RU)",
        "project_label": "Project:",
        "mode_label": "Routing mode:",
        "save_mode": "Save mode",
        "sync_fts": "Sync FTS5",
        "run_step": "Run task_loop step",
        "save_exit": "Save session & exit",
        "telemetry_title": "Telemetry & Memory Guard",
        "calls": "Calls",
        "errors": "Errors",
        "tokens": "Tokens",
        "recent_events": "Recent events",
        "no_events": "(no events)",
        "fts_title": "Memory search (FTS5)",
        "fts_placeholder": "Query workspace.db (prompts, tasks, decisions)...",
        "search_btn": "Search",
        "log_title": "Prompts, instructions & action log",
        "ready": "(ready)",
        "prompt_hint_title": "Prompts & Instructions (RU default)",
        "prompt_hint_body": (
            "1. Stateless LLM: rely on memory/STATE.md, memory/HANDOFF.md, and memory/DECISIONS.md.\n"
            "2. Token economy: use SEARCH/REPLACE or unified diff instead of full file dumps.\n"
            "3. Hard caps: keep STATE.md <= 50 lines and AGENTS.md <= 100 lines.\n"
            "4. Drag the bottom-right corner of any resizable field or card horizontally and vertically."
        ),
        "state_title": "memory/STATE.md (current state)",
        "handoff_title": "memory/HANDOFF.md (context handoff)",
        "saved_mode": "Saved routing mode {mode} for project {project}",
        "session_saved_msg": "Session saved from dashboard for {project}",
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
    * {{ box-sizing: border-box; }}
    body {{ font-family: Segoe UI, Arial, sans-serif; margin: 20px; background: #111418; color: #e6edf3; }}
    .topbar {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; }}
    .lang-btn {{ display: inline-block; background: #1f6feb; color: #ffffff; border: 1px solid #388bfd; border-radius: 6px; padding: 6px 14px; text-decoration: none; font-weight: 700; }}
    .row {{ display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 16px; align-items: flex-start; }}
    .card {{ background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 14px; min-width: 320px; min-height: 160px; flex: 1 1 380px; resize: both; overflow: auto; }}
    h1, h2 {{ margin: 0 0 10px 0; font-size: 16px; }}
    select, input, button {{ background: #0d1117; color: #e6edf3; border: 1px solid #30363d; border-radius: 6px; padding: 6px 10px; }}
    input.resizable-input {{ resize: both; overflow: auto; min-width: 220px; min-height: 32px; }}
    button {{ background: #238636; border-color: #2ea043; cursor: pointer; font-weight: 600; }}
    pre.resizable-box {{ background: #0d1117; padding: 10px; border: 1px solid #30363d; border-radius: 6px; overflow: auto; width: 100%; min-width: 240px; min-height: 110px; height: 180px; resize: both; font-size: 12px; margin: 0 0 10px 0; }}
    .list-box {{ background: #0d1117; padding: 8px 12px 8px 26px; border: 1px solid #30363d; border-radius: 6px; overflow: auto; min-width: 240px; min-height: 80px; max-height: 360px; resize: both; margin: 0; }}
    .kpi {{ display: flex; gap: 18px; font-size: 14px; margin-bottom: 10px; flex-wrap: wrap; }}
  </style>
</head>
<body>
  <div class="topbar">
    <h1>{html.escape(t["title"])} — <code>{html.escape(active_proj)}</code></h1>
    <a class="lang-btn" href="{html.escape(switch_url)}" title="{html.escape(t["switch_lang_title"])}">{html.escape(t["switch_lang_btn"])}</a>
  </div>

  <div class="card" id="card-controls" style="margin-bottom:16px; min-height:auto;">
    <form method="POST" action="/action" style="display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
      <input type="hidden" name="lang" value="{html.escape(cur_lang)}" />
      <label>{html.escape(t["project_label"])} <select name="project">{options_html}</select></label>
      <label>{html.escape(t["mode_label"])} <select name="mode">{mode_options}</select></label>
      <button type="submit" name="op" value="save_mode">{html.escape(t["save_mode"])}</button>
      <button type="submit" name="op" value="sync_fts">{html.escape(t["sync_fts"])}</button>
      <button type="submit" name="op" value="run_step">{html.escape(t["run_step"])}</button>
      <button type="submit" name="op" value="save_exit">{html.escape(t["save_exit"])}</button>
    </form>
  </div>

  <div class="row">
    <div class="card" id="card-telemetry">
      <h2>{html.escape(t["telemetry_title"])}</h2>
      <div class="kpi">
        <span>{html.escape(t["calls"])}: <b>{stats["calls"]}</b></span>
        <span>{html.escape(t["errors"])}: <b>{stats["errors"]}</b></span>
        <span>{html.escape(t["tokens"])}: <b>{int(stats["in_tokens"]) + int(stats["out_tokens"])}</b> (in={stats["in_tokens"]}, out={stats["out_tokens"]})</span>
      </div>
      <pre class="resizable-box" id="box-guard">{html.escape(guard_out)}</pre>
      <h2>{html.escape(t["recent_events"])}</h2>
      <ul class="list-box" id="list-events">{events_html}</ul>
    </div>

    <div class="card" id="card-fts-log">
      <h2>{html.escape(t["fts_title"])}</h2>
      <form method="GET" action="/" style="display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; align-items:flex-start;">
        <input type="hidden" name="project" value="{html.escape(active_proj)}" />
        <input type="hidden" name="lang" value="{html.escape(cur_lang)}" />
        <input class="resizable-input" id="input-fts" type="text" name="q" value="{html.escape(fts_query)}" placeholder="{html.escape(t["fts_placeholder"])}" />
        <button type="submit">{html.escape(t["search_btn"])}</button>
      </form>
      <ul class="list-box" id="list-fts" style="margin-bottom:10px;">{fts_html}</ul>
      <h2>{html.escape(t["log_title"])}</h2>
      <pre class="resizable-box" id="box-log">{html.escape(combined_log)}</pre>
    </div>
  </div>

  <div class="row">
    <div class="card" id="card-state">
      <h2>{html.escape(t["state_title"])}</h2>
      <pre class="resizable-box" id="box-state" style="height:240px;">{html.escape(state_txt)}</pre>
    </div>
    <div class="card" id="card-handoff">
      <h2>{html.escape(t["handoff_title"])}</h2>
      <pre class="resizable-box" id="box-handoff" style="height:240px;">{html.escape(handoff_txt)}</pre>
    </div>
  </div>

  <script>
    (function () {{
      const STORAGE_KEY = "relayforge_sizes_v1";
      let saved = {{}};
      try {{ saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{{}}"); }} catch (e) {{ saved = {{}}; }}

      const targets = document.querySelectorAll(".card, .resizable-box, .list-box, .resizable-input");
      targets.forEach((el, idx) => {{
        const key = el.id || ("el_" + idx);
        if (saved[key]) {{
          if (saved[key].w) el.style.width = saved[key].w;
          if (saved[key].h) el.style.height = saved[key].h;
        }}
        if (window.ResizeObserver) {{
          const ro = new ResizeObserver(() => {{
            saved[key] = {{ w: el.style.width || (el.offsetWidth + "px"), h: el.style.height || (el.offsetHeight + "px") }};
            try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(saved)); }} catch (e) {{}}
          }});
          ro.observe(el);
        }}
      }});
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
            op = (form.get("op") or [""])[0]
            lang = normalize_lang((form.get("lang") or ["ru"])[0])
            t = I18N[lang]
            log_text = ""
            try:
                proj_dir = safe_project_path(root, proj)
                if op == "save_mode":
                    set_routing_mode(proj_dir, mode)
                    log_text = t["saved_mode"].format(mode=mode, project=proj_dir.name)
                elif op == "sync_fts":
                    log_text = run_cli_script("task_loop.py", [str(proj_dir), "--sync-only"])
                elif op == "run_step":
                    log_text = run_cli_script("task_loop.py", [str(proj_dir), "--rollback-on-blocked"])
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
                html_doc = render_page(root, proj_dir.name, action_log=log_text, lang=lang)
                self._send_html(html_doc, 200)
            except Exception as exc:
                html_doc = render_page(root, proj, action_log=f"ERROR: {exc}", lang=lang)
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