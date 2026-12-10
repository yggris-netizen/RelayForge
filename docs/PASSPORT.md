# RelayForge: паспорт проекта
Обновлено: 2026-12-10
Расположение на диске: C:\Projects\RelayForge\docs\PASSPORT.md

## Назначение и архитектура
RelayForge — локальный оркестратор и изолированное многопроектное рабочее пространство для LLM-разработки с ролевым циклом (`Architect`, `Prompt-Engineer`, `Coder`, `Reviewer`), контролем бюджета контекста, diff-патчами и гибридной маршрутизацией моделей (локальные Ollama / LM Studio + облачный OpenRouter / LiteLLM).

## Структура каталогов (`C:\Projects\RelayForge`)
- `AGENTS.md` — единый файл правил проекта.
- `docs/` — документация проекта (`STATE.md`, `PASSPORT.md`, `ORCHESTRATOR_PLAN.md`, `HISTORY.md`, `archive/`).
- `core/` — модули ядра оркестратора.
- `shared/` — шаблоны (`shared/templates/*`) и общие скиллы (`shared/skills/diff-only-edit/SKILL.md`).
- `infra/` — конфигурации инфраструктуры (`infra/litellm/config.yaml`, `infra/n8n/relayforge-orchestrator.json`).
- `projects/` — изолированные рабочие пространства проектов (`demo-app`, `demo-app-exp`, `news-agent`), каждое со своими настройками и `memory/` (`STATE.md`, `HANDOFF.md`, `DECISIONS.md`, `workspace.db`).

## Основные модули (`core/`)
- `init_project.py` — инициализация проекта, БД SQLite (`WAL` + `FTS5`) и конфигов (`--source-repo`, `--routing-mode`).
- `model_router.py`, `router_adapter.py` — ролевая маршрутизация, цепочки `fallback_models` / `fallbacks`, учёт дневных лимитов `RPD`.
- `context_compiler.py`, `repo_map.py` — сборка контекста ролей (`compact` / `full`) и карта репозитория.
- `diff_applier.py` — применение патчей `SEARCH/REPLACE` и `unified diff`.
- `runner.py`, `task_loop.py` — запуск ролевого цикла, тестов, циклов исправлений, чекпоинтов, отката и FTS5-синхронизации.
- `memory_guard.py` — проверка лимитов строк файлов памяти.
- `mcp_workspace_server.py` — MCP-инструменты телеметрии и поиска по FTS5.
- `telemetry_report.py` — отчёт по метрикам вызовов, задержкам, токенам, фолбэкам и ошибкам.
- `dashboard.py` — локальная панель управления.
- `attach_repo.py`, `session_exit.py` — привязка репозиториев и завершение сессии.

## Базовые команды
- Проверка синтаксиса: `$env:PYTHONIOENCODING="utf-8"; py -3 -m compileall -q C:\Projects\RelayForge\core`
- Проверка лимитов памяти проекта: `py -3 C:\Projects\RelayForge\core\memory_guard.py <project_dir>`
- Отчёт телеметрии проекта: `py -3 C:\Projects\RelayForge\core\telemetry_report.py <project_dir>`
- Статус репозитория: `git --no-pager status --short -uno`