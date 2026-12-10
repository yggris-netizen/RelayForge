# RelayForge: state
Updated: 2026-12-10 10:12 UTC | File: docs/STATE.md

## Focus
- Orchestrator core (core/, shared/, infra/) isolated from projects/*; dashboard running on 127.0.0.1:8765.

## Done
- Updated core/dashboard.py: 3-column layout, settings popover (#btn-toggle-settings / #settings-panel) with height presets, font size (A-/A/A+) and layout reset, plus vertical scroll in #list-fts, #textarea-task, #box-stream and #list-events.
- Committed dashboard/launcher updates (6d6fbef) and shared/skills/diff-only-edit/SKILL.md (6a01b1b) without touching .env or *.db.
- Checked local endpoints: Ollama (11434) OK (200) with qwen2.5-coder:7b, deepseek-r1:7b, nomic-embed-text:latest, akdengi/saiga-llama3-8b:latest; LM Studio (1234), LiteLLM (4000) and n8n (5678) DOWN.

## Next
- Sync docs/STATE.md and docs/HISTORY.md with project-RelayForge notebook and continue tasks as needed.
