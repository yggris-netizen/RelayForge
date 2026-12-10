### Состояние: news-agent (RelayForge)
Обновлено: 2026-12-09
Расположение файла: C:\Projects\RelayForge\projects\news-agent\memory\STATE.md

#### Правила работы
* Строгий фокус на основных задачах; второстепенные задачи откладываются.
* В начале нового чата читать AGENTS.md, memory/STATE.md, memory/HANDOFF.md и memory/DECISIONS.md.
* Перед завершением чата обновлять документы и синхронизировать память в FTS5.

#### Выполненные работы по ядру RelayForge
* [x] core/dashboard.py: UTF-8 для подпроцессов, безопасное разрешение пути проекта с уведомлением при фолбэке, обновление routing.mode в project.yaml.
* [x] core/model_router.py: поддержка fallback_models / fallbacks и перенос маршрутов с исчерпанным RPD в хвост цепочки.
* [x] core/init_project.py: добавлены флаги --source-repo и --routing-mode.
* [x] core/runner.py и core/task_loop.py: фиксация [patch-error] в циклах исправлений и FTS5-синхронизация при любом завершении задачи.

#### Проекты и задачи
* Проекты в projects/: demo-app, demo-app-exp, news-agent.
* В news-agent выполнены задачи NA-001..NA-009.

#### Блокеры
* Нет.

#### Следующий шаг
* Проверить memory_guard.py и телеметрию на news-agent либо выполнить следующий шаг цикла задач.