# RelayForge: история работ
Обновлено: 2026-12-10
Расположение на диске: C:\Projects\RelayForge\docs\HISTORY.md

## 2026-12-07 — Базовый каркас
- Создана структура C:\Projects\RelayForge (core/, shared/, infra/, projects/), схема SQLite WAL + FTS5, шаблоны, 	ask_loop.py, 
unner.py, memory_guard.py, 	elemetry_report.py, mcp_workspace_server.py.
- Проведены первые прогоны цикла и проверок MCP на projects/demo-app.

## 2026-12-08 — Расширение ядра и проекты
- Добавлены ttach_repo.py, 
outer_adapter.py, session_exit.py, расширен dashboard.py.
- Разобраны расхождения маршрутизации, фолбэки при HTTP 429 и ограничение циклов BLOCKED_MAX_CYCLES; созданы projects/demo-app-exp и projects/news-agent.

## 2026-12-09 — Устойчивость цикла и маршрутизация
- В core/dashboard.py добавлены UTF-8 для подпроцессов, безопасный выбор проекта с уведомлением и обновление 
outing.mode.
- В core/model_router.py добавлены allback_models / allbacks и понижение маршрутов с исчерпанным RPD.
- В core/init_project.py добавлены --source-repo и --routing-mode.
- В core/runner.py и core/task_loop.py добавлены фиксация [patch-error] и FTS5-синхронизация при любом завершении шага; проведена проверка py_compile.
- Актуализированы файлы памяти в projects/news-agent/memory/.

## 2026-12-10 — Единые правила и документация в docs/
- Сформирован единый корневой AGENTS.md и приведены в соответствие документы в docs/ (STATE.md, PASSPORT.md, ORCHESTRATOR_PLAN.md, HISTORY.md), синхронизированные с блокнотом project-RelayForge.
## 2026-12-09 23:56 UTC
- Проверен единый контракт маршрутизации/ключей и запуск Architect -> Coder.
- Проверены откат к чекпоинту при BLOCKED_MAX_CYCLES и лимиты памяти (memory_guard.py).
- Пройдена компиляция модулей контекста, патчей и dashboard.py (без коммита).
## 2026-12-09 23:57 UTC
- Проверен единый контракт маршрутизации/ключей и запуск Architect -> Coder.
- Проверены откат к чекпоинту при BLOCKED_MAX_CYCLES и лимиты памяти (memory_guard.py).
- Пройдена компиляция модулей контекста, патчей и dashboard.py (без коммита).
## 2026-12-10 00:06 UTC
- Проверены infra/litellm/config.yaml и infra/n8n/relayforge-orchestrator.json.
- Снят отчёт telemetry_report.py по demo-app (121 calls, 40 errors, 27 fallbacks, 15 patch_apply_failed).
## 2026-12-10 00:12 UTC
- Обновлён core/diff_applier.py и проверена его компиляция.
- Проверена генеральная уборка: лишних файлов вне .venv/.venv-1 не найдено.

## 2026-12-10 05:53 UTC
- Checked orchestrator core, telemetry, LiteLLM config, endpoints, and docs/STATE.md.
## 2026-12-10 10:11 UTC
- Updated core/dashboard.py (settings popover with presets, font size A-/A/A+, reset, and vertical scroll in #list-fts, #textarea-task, #box-stream, #list-events) and committed 6d6fbef.
- Committed shared/skills/diff-only-edit/SKILL.md in 6a01b1b; kept .env and *.db untouched.
- Checked local endpoints: Ollama 200 OK; LM Studio, LiteLLM, and n8n DOWN.
## 2026-12-10 10:12 UTC
- Updated core/dashboard.py (settings popover with presets, font size A-/A/A+, reset, and vertical scroll in #list-fts, #textarea-task, #box-stream, #list-events) and committed 6d6fbef.
- Committed shared/skills/diff-only-edit/SKILL.md in 6a01b1b; kept .env and *.db untouched.
- Verified 127.0.0.1:8765/?lang=ru returns HTTP 200 and checked local endpoints (Ollama 200 OK; LM Studio, LiteLLM, and n8n DOWN).

## 2026-12-10 13:33 UTC
* Updated core/model_router.py with openai provider and local Ollama fallback defaults (HEAD 4bc38bd); kept .env and *.db untouched.
* Verified Ollama on 127.0.0.1:11434 (ONLINE, 4 models: qwen2.5-coder:7b, deepseek-r1:7b, nomic-embed-text:latest, akdengi/saiga-llama3-8b:latest) and dashboard on 127.0.0.1:8765/?lang=ru (HTTP 200).
* Updated docs/STATE.md and docs/HISTORY.md.

## 2026-12-10 13:36 UTC
* Normalized and JSON-validated JS template strings in infra/n8n/relayforge-orchestrator.json (Normalize Task Payload and Build Memory Sync Primary/Fallback); kept .env and *.db untouched.
* Updated docs/STATE.md and docs/HISTORY.md at HEAD 4bc38bd.

## 2026-12-10 13:43 UTC
* Ran compileall on core/ (exit 0) and core/telemetry_report.py for projects/demo-app (135 calls, 27 fallbacks, 6 patch_applied, 20 patch_apply_failed, 4 checkpoint_rollback) at HEAD 149ca34.
* Updated docs/STATE.md and docs/HISTORY.md; kept .env, keys, and *.db untouched.
