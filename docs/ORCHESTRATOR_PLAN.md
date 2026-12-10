# RelayForge: план завершения оркестратора
Обновлено: 2026-12-10
Расположение на диске: C:\Projects\RelayForge\docs\ORCHESTRATOR_PLAN.md

## 1. Ядро маршрутизации и инициализации
- [x] core/model_router.py: цепочки allback_models / allbacks и перенос маршрутов с исчерпанным RPD в хвост списка (py_compile и проверка маршрутов пройдены).
- [x] core/init_project.py: добавлены флаги --source-repo и --routing-mode с записью в project.yaml (py_compile пройден).
- [ ] Сверить единый выбор provider, model, ase_url и pi_key в model_router.py, outer_adapter.py, unner.py, 	ask_loop.py и шаблонах shared/templates/*.

## 2. Надёжность цикла выполнения и отката
- [x] core/runner.py и core/task_loop.py: фиксация [patch-error] в циклах исправлений и синхронизация памяти в FTS5 при любом исходе шага (py_compile пройден).
- [ ] Проверить ollback_to_latest_checkpoint при BLOCKED_MAX_CYCLES, запуск тестов через sys.executable и контроль лимитов core/memory_guard.py.

## 3. Контекст, патчи и панель управления
- [x] core/dashboard.py: UTF-8 для подпроцессов, безопасный фолбэк каталога проекта с уведомлением и обновление outing.mode в project.yaml.
- [ ] Проверить core/repo_map.py, core/context_compiler.py и core/diff_applier.py на сборку контекста ролей и применение SEARCH/REPLACE / unified diff.

## 4. Провайдеры, MCP, n8n и телеметрия
- [ ] Сверить infra/litellm/config.yaml, локальные эндпоинты (Ollama / LM Studio) и облачные маршруты с доступными моделями.
- [ ] Проверить core/mcp_workspace_server.py (телеметрия и FTS5) и infra/n8n/relayforge-orchestrator.json.
- [ ] Прогнать сквозную проверку компиляции (compileall / py_compile) и отчёт core/telemetry_report.py.