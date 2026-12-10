from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from repo_map import build_repo_map


@dataclass(frozen=True)
class SkillMeta:
    name: str
    description: str
    path: Path


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, int(len(text) / 3.5))


def _trim_to_tokens(text: str, max_tokens: int) -> tuple[str, bool]:
    if max_tokens <= 0:
        return "", bool(text)
    if estimate_tokens(text) <= max_tokens:
        return text, False
    max_chars = max(1, int(max_tokens * 3.5))
    if max_chars <= 40:
        return text[:max_chars], True
    clipped = text[: max_chars - 24].rstrip()
    return f"{clipped}\n...[TRUNCATED_BY_BUDGET]", True


def _check_line_limit(path: Path, max_lines: int) -> str:
    content = path.read_text(encoding="utf-8")
    lines = content.splitlines()
    if len(lines) > max_lines:
        raise ValueError(f"{path.name} exceeds limit ({len(lines)} > {max_lines} lines).")
    return content.strip()


def discover_skills(project_dir: Path) -> list[SkillMeta]:
    skills_dir = project_dir / "skills"
    if not skills_dir.exists():
        return []
    found: list[SkillMeta] = []
    for skill_md in sorted(skills_dir.rglob("SKILL.md")):
        raw = skill_md.read_text(encoding="utf-8")
        name = skill_md.parent.name
        desc = ""
        fm_match = re.match(r"^---\s*\n(.*?)\n---", raw, flags=re.DOTALL)
        if fm_match:
            fm = fm_match.group(1)
            n_m = re.search(r"^name:\s*(.+)$", fm, flags=re.MULTILINE)
            d_m = re.search(r"^description:\s*(.+)$", fm, flags=re.MULTILINE)
            if n_m:
                name = n_m.group(1).strip().strip("'\"")
            if d_m:
                desc = d_m.group(1).strip().strip("'\"")
        if not desc:
            for line in raw.splitlines():
                s = line.strip()
                if s and not s.startswith("---") and not s.startswith("#"):
                    desc = s[:120]
                    break
        found.append(SkillMeta(name=name, description=desc or "No description", path=skill_md))
    return found


def extract_active_decisions(decisions_path: Path, profile: str) -> str:
    if not decisions_path.exists():
        return ""
    raw = decisions_path.read_text(encoding="utf-8")
    blocks = re.split(r"(?=^##\s+ADR-)", raw, flags=re.MULTILINE)
    active: list[str] = []
    for block in blocks:
        b = block.strip()
        if not b.startswith("## ADR-"):
            continue
        if re.search(r"Status:\s*`?SUPERSEDED`?", b, flags=re.IGNORECASE):
            continue
        if profile == "compact":
            lines = [
                ln for ln in b.splitlines()
                if ln.startswith("## ADR-") or re.match(r"^-\s*(Status|Decision):", ln, flags=re.IGNORECASE)
            ]
            active.append("\n".join(lines))
        else:
            active.append(b)
    return "\n\n".join(active)


def load_full_skills(project_dir: Path, active_skill_names: list[str]) -> str:
    if not active_skill_names:
        return ""
    available = {s.name: s for s in discover_skills(project_dir)}
    chunks: list[str] = []
    for req in active_skill_names:
        meta = available.get(req)
        if not meta:
            chunks.append(f"[SKILL {req}: NOT FOUND]")
            continue
        chunks.append(f"### Loaded Skill: {meta.name}\n{meta.path.read_text(encoding='utf-8').strip()}")
    return "\n\n".join(chunks)


def compile_context(
    project_dir: Path,
    role: str,
    task_prompt: str,
    profile: str = "compact",
    max_tokens: int = 4000,
    active_skills: list[str] | None = None,
    diff_text: str = "",
    test_output: str = "",
    include_repo_map: bool | None = None,
    agents_max_lines: int = 100,
    state_max_lines: int = 50,
) -> dict[str, object]:
    if profile not in ("compact", "full"):
        raise ValueError(f"Unsupported profile '{profile}'.")

    project_dir = project_dir.resolve()
    memory_dir = project_dir / "memory"

    agents_text = _check_line_limit(project_dir / "AGENTS.md", agents_max_lines)
    state_text = _check_line_limit(memory_dir / "STATE.md", state_max_lines)
    handoff_text = (memory_dir / "HANDOFF.md").read_text(encoding="utf-8").strip()
    decisions_text = extract_active_decisions(memory_dir / "DECISIONS.md", profile=profile)

    skills_meta = discover_skills(project_dir)
    skill_index = "\n".join(f"- `{s.name}`: {s.description}" for s in skills_meta) or "- None"
    loaded_skills = load_full_skills(project_dir, active_skills or [])

    if include_repo_map is None:
        include_repo_map = (profile == "full") and (role in ("Architect", "Coder"))

    repo_map_text = ""
    if include_repo_map and (project_dir / "src").exists():
        repo_map_text = build_repo_map(
            project_dir / "src",
            include_docstrings=(profile == "full"),
            max_files=80 if profile == "full" else 25,
        )

    anchor_block = (
        "## ANCHOR BLOCK (ENFORCED)\n"
        f"- Active Role: {role} | Profile: {profile}\n"
        "- Do NOT invent file paths, APIs, or test results.\n"
        "- Output SEARCH/REPLACE blocks or unified diff only (no full-file rewrites).\n"
        "- For reviews, output APPROVED or numbered BLOCKER items."
    )

    top = [
        f"# ROLE: {role}",
        "## PROJECT RULES (AGENTS.md)\n" + agents_text,
        "## AVAILABLE SKILLS\n" + skill_index,
    ]
    if loaded_skills:
        top.append(loaded_skills)
    if decisions_text:
        top.append("## ACTIVE DECISIONS\n" + decisions_text)
    system_prompt = "\n\n".join(top)

    mid = [
        "## CURRENT STATE (STATE.md)\n" + state_text,
        "## HANDOFF (HANDOFF.md)\n" + handoff_text,
    ]
    if repo_map_text:
        mid.append("## REPO MAP\n" + repo_map_text)
    if diff_text.strip():
        mid.append("## DIFF\n```diff\n" + diff_text.strip() + "\n```")
    if test_output.strip():
        mid.append("## TEST OUTPUT\n```text\n" + test_output.strip() + "\n```")
    mid.append("## TASK\n" + task_prompt.strip())
    mid.append(anchor_block)
    user_prompt_raw = "\n\n".join(mid)

    sys_budget = max(300, int(max_tokens * 0.45))
    usr_budget = max(300, max_tokens - sys_budget)

    system_final, sys_trunc = _trim_to_tokens(system_prompt, sys_budget)
    user_final, usr_trunc = _trim_to_tokens(user_prompt_raw, usr_budget)

    return {
        "role": role,
        "profile": profile,
        "max_tokens": max_tokens,
        "estimated_tokens": estimate_tokens(system_final) + estimate_tokens(user_final),
        "truncated": sys_trunc or usr_trunc,
        "system": system_final,
        "user": user_final,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compile token-budgeted context.")
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("--role", default="Coder", choices=["Architect", "Prompt-Engineer", "Coder", "Reviewer"])
    parser.add_argument("--profile", default="compact", choices=["compact", "full"])
    parser.add_argument("--max-tokens", type=int, default=3500)
    parser.add_argument("--skill", action="append", dest="skills", default=[])
    parser.add_argument("--task", default="Prepare next minimal step.")
    args = parser.parse_args()

    pkt = compile_context(
        project_dir=args.project_dir,
        role=args.role,
        task_prompt=args.task,
        profile=args.profile,
        max_tokens=args.max_tokens,
        active_skills=args.skills,
    )
    print(f"Role={pkt['role']} Profile={pkt['profile']} EstTokens={pkt['estimated_tokens']}/{pkt['max_tokens']} Truncated={pkt['truncated']}")
    print("--- SYSTEM ---")
    print(pkt["system"])
    print("--- USER ---")
    print(pkt["user"])


if __name__ == "__main__":
    main()