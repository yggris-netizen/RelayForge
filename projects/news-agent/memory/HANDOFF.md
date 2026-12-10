### Передача контекста: news-agent (RelayForge)
Время: 2026-12-09
Расположение файла: C:\Projects\RelayForge\projects\news-agent\memory\HANDOFF.md

#### Цель
Перенести актуальное состояние ядра RelayForge и проектов (demo-app, demo-app-exp, news-agent) в новый чат без потери контекста.

#### Выполнено
* Обновлены и проверены py_compile модули core/dashboard.py, core/model_router.py, core/init_project.py, core/runner.py и core/task_loop.py.
* Проверена работа build_role_routes с fallback_models и дневными лимитами RPD.
* Сверена документация и состояние памяти проекта.

#### Причина переключения
Подготовка чистого и полного контекста для продолжения работы в новом чате.

#### Следующий шаг
* В новом чате прочитать AGENTS.md, memory/STATE.md, memory/HANDOFF.md и memory/DECISIONS.md.
* Запустить проверку memory_guard.py и телеметрии news-agent либо перейти к следующей задаче.