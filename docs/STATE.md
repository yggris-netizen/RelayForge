### RelayForge: состояние
Обновлено: 2026-12-09 23:57 UTC | Файл: docs/STATE.md

#### Текущий фокус
- Ядро оркестратора (core/, shared/, infra/) по docs/ORCHESTRATOR_PLAN.md отдельно от задач в projects/*.

#### Выполнено и проверено
- Единый контракт provider/model/base_url/api_key, --mode/--provider/--model, --start-role Architect -> Coder и шаблоны shared/templates/.
- Откат к чекпоинту при BLOCKED_MAX_CYCLES, лимиты памяти (memory_guard.py) и compileall модулей core/.
- Проверка контекста, патчей и дашборда (context_compiler.py, repo_map.py, diff_applier.py, dashboard.py, mcp_workspace_server.py).

#### Отложено / следующий шаг
- Задачи внутри projects/* (demo-app, demo-app-exp, news-agent) отложены до стабилизации ядра.
- Синхронизировать блокнот project-RelayForge и при необходимости подтвердить git commit.
