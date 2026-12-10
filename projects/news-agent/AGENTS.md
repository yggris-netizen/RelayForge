# AGENTS.md — news-agent (RelayForge Workspace)

## Target Project
- Source repo: `C:\Users\yggri\Projects\News_agent` (linked at `src/`)
- Domain: News_agent pipeline and modules in `C:\Users\yggri\Projects\News_agent`.

## Hard Constraints & Safety
- Never modify SQLite databases (such as `seen_videos.db`) or backups without an explicit backup and owner approval.
- Never read/modify `.env`, `cookies.txt`, tokens, or API keys.
- Keep `memory/STATE.md` <= 50 lines and `AGENTS.md` <= 100 lines.

## Execution & Verification
- Keep diffs minimal and scoped to the task; use `SEARCH/REPLACE` or unified diff.
- Do not run live external network/bot calls in unit checks unless explicitly requested.