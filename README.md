# RelayForge

Local orchestrator and isolated multi-project workspace for LLM-assisted software development with a role-based loop (`Architect`, `Prompt-Engineer`, `Coder`, `Reviewer`), context budget control, diff-only patches, and hybrid model routing (local Ollama / LM Studio + cloud OpenRouter / LiteLLM).

[??????? ??????](README.ru.md)

## Key Features

- Role-based cycle: `Architect`, `Prompt-Engineer`, `Coder`, and `Reviewer` with `STATE.md`, `HANDOFF.md`, and `DECISIONS.md`.
- Hybrid routing and fallbacks: `local-first`, `hybrid`, and `cloud-first` modes, `fallback_models` / `fallbacks`, and RPD quota tracking.
- Context and memory guardrails: role context compilation (`compact` / `full`), repository map, and `memory_guard.py` (`STATE.md <= 50`, `AGENTS.md <= 100`).
- Safe patches and rollback: `SEARCH/REPLACE` and `unified diff` patches, `[patch-error]` tracking, and rollback on `BLOCKED_MAX_CYCLES`.
- Memory, MCP, and telemetry: `SQLite (WAL + FTS5)`, `mcp_workspace_server.py`, and `telemetry_report.py`.
- Project isolation and UI: `init_project.py` (`--source-repo`, `--routing-mode`) and `dashboard.py`.

## Verification

```powershell
py -3 -m compileall -q core
py -3 core\memory_guard.py <path_to_project_dir>
py -3 core\telemetry_report.py <path_to_project_dir>
```

## License

Licensed under the [MIT](LICENSE) License.
