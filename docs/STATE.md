### RelayForge: state
Updated: 2026-12-10 13:36 UTC | File: docs/STATE.md
#### Focus
* Orchestrator core (core/, shared/, infra/) per docs/ORCHESTRATOR_PLAN.md isolated from projects/*.
#### Done
* Updated core/model_router.py (openai provider, daily_free_limit_rpd / web_search / fallback routing to local Ollama) and validated py_compile; HEAD is 4bc38bd.
* Normalized and JSON-validated JS code in infra/n8n/relayforge-orchestrator.json (Normalize Task Payload and Build Memory Sync Primary/Fallback).
* Committed dashboard/launcher updates (6d6fbef) and shared/skills/diff-only-edit/SKILL.md (6a01b1b); verified 127.0.0.1:8765/?lang=ru (HTTP 200) and Ollama on 127.0.0.1:11434 (ONLINE, 4 models); kept .env and *.db untouched.
#### Next
* Commit pending tracked changes after explicit approval and sync docs/STATE.md and docs/HISTORY.md with project-RelayForge notebook.
